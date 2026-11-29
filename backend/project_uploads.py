import hashlib
import json
import shutil
import stat
import uuid
import zipfile

from pathlib import Path, PurePosixPath

from fastapi import APIRouter, File, HTTPException, UploadFile

from database import get_connection


router = APIRouter()

BASE_DIR = Path(__file__).resolve().parent
UPLOAD_DIR = BASE_DIR / "uploads"

MAX_ARCHIVE_SIZE = 25 * 1024 * 1024
MAX_EXTRACTED_SIZE = 250 * 1024 * 1024
MAX_FILE_SIZE = 50 * 1024 * 1024
MAX_FILES = 5000
MAX_COMPRESSION_RATIO = 200

IGNORED_PARTS = {
    ".git", ".venv", "venv", "__pycache__",
    "node_modules", ".pytest_cache", ".mypy_cache",
}

BLOCKED_NAMES = {
    ".env", ".env.local", ".env.production",
    ".env.development", "id_rsa", "id_ed25519",
}

BLOCKED_SUFFIXES = {".pem", ".key", ".p12", ".pfx"}


def _is_blocked_file(name):
    lowered = name.lower()
    filename = PurePosixPath(lowered).name

    return (
        filename in BLOCKED_NAMES
        or filename.endswith(".pem")
        or filename.endswith(".key")
        or filename.endswith(".p12")
        or filename.endswith(".pfx")
    )


def _project_readiness(project_root):
    python_files = []
    pytest_files = []
    workflows = []

    for path in project_root.rglob("*"):
        if not path.is_file():
            continue

        relative = path.relative_to(project_root)

        if any(part in IGNORED_PARTS for part in relative.parts):
            continue

        if path.suffix == ".py":
            python_files.append(relative.as_posix())

        if (
            "tests" in relative.parts
            and path.suffix == ".py"
            and (
                path.name.startswith("test_")
                or path.name.endswith("_test.py")
            )
        ):
            pytest_files.append(relative.as_posix())

        if (
            len(relative.parts) >= 3
            and relative.parts[:2] == (".github", "workflows")
            and path.suffix.lower() in {".yml", ".yaml"}
        ):
            workflows.append(relative.as_posix())

    has_python = bool(python_files)
    has_tests = bool(pytest_files)
    has_requirements = (project_root / "requirements.txt").is_file()
    has_workflow = bool(workflows)

    checks = [
        {
            "name": "Python source files",
            "status": "passed" if has_python else "missing",
            "details": f"{len(python_files)} Python file(s) found",
        },
        {
            "name": "Pytest test files",
            "status": "passed" if has_tests else "missing",
            "details": f"{len(pytest_files)} test file(s) found in tests/",
        },
        {
            "name": "requirements.txt",
            "status": "passed" if has_requirements else "optional",
            "details": (
                "Dependency file found"
                if has_requirements
                else "Optional for projects using only Python standard library"
            ),
        },
        {
            "name": "GitHub Actions workflow",
            "status": "passed" if has_workflow else "optional",
            "details": (
                "Workflow file found"
                if has_workflow
                else "Required for automatic GitHub Actions monitoring, not ZIP analysis"
            ),
        },
    ]

    return {
        "checks": checks,
        "python_files": python_files[:100],
        "pytest_files": pytest_files[:100],
        "workflow_files": workflows[:50],
        "ready_for_local_analysis": has_python and has_tests,
        "ready_for_github_monitoring": (
            has_python and has_tests and has_workflow
        ),
        "supported_runtime": "Python + pytest",
    }


def _extract_archive(archive_path, destination):
    destination_resolved = destination.resolve()
    seen_names = set()
    total_size = 0
    file_count = 0

    with zipfile.ZipFile(archive_path, "r") as archive:
        entries = archive.infolist()

        if not entries:
            raise ValueError("The ZIP archive is empty.")

        for info in entries:
            name = info.filename

            if not name or "\\" in name or "\x00" in name:
                raise ValueError("The archive contains an invalid path.")

            relative = PurePosixPath(name)

            if relative.is_absolute() or any(
                part in {"..", "."} for part in relative.parts
            ):
                raise ValueError("The archive contains an unsafe path.")

            if relative.parts and ":" in relative.parts[0]:
                raise ValueError("The archive contains an unsafe path.")

            normalized = relative.as_posix().rstrip("/").lower()

            if normalized in seen_names:
                raise ValueError("The archive contains duplicate paths.")

            seen_names.add(normalized)

            if info.flag_bits & 0x1:
                raise ValueError("Password-protected ZIP files are not supported.")

            unix_mode = info.external_attr >> 16

            if stat.S_ISLNK(unix_mode):
                raise ValueError("Symbolic links are not allowed in uploads.")

            if info.is_dir():
                continue

            file_count += 1

            if file_count > MAX_FILES:
                raise ValueError("The archive contains too many files.")

            if _is_blocked_file(name):
                raise ValueError(
                    f"Credential-like file rejected: {PurePosixPath(name).name}"
                )

            if info.file_size > MAX_FILE_SIZE:
                raise ValueError("An individual file exceeds the size limit.")

            total_size += info.file_size

            if total_size > MAX_EXTRACTED_SIZE:
                raise ValueError("The extracted project exceeds the size limit.")

            if (
                info.file_size > 1024 * 1024
                and info.compress_size > 0
                and info.file_size / info.compress_size > MAX_COMPRESSION_RATIO
            ):
                raise ValueError("The archive has a suspicious compression ratio.")

            output_path = (destination / Path(*relative.parts)).resolve()

            if (
                output_path != destination_resolved
                and destination_resolved not in output_path.parents
            ):
                raise ValueError("The archive contains a path traversal attempt.")

            if any(part in IGNORED_PARTS for part in relative.parts):
                continue

            output_path.parent.mkdir(parents=True, exist_ok=True)

            written = 0

            with archive.open(info, "r") as source:
                with output_path.open("wb") as target:
                    while True:
                        chunk = source.read(1024 * 1024)

                        if not chunk:
                            break

                        written += len(chunk)

                        if written > info.file_size or written > MAX_FILE_SIZE:
                            raise ValueError("Extracted file size exceeded its limit.")

                        target.write(chunk)

            if written != info.file_size:
                raise ValueError("An archive entry has an inconsistent file size.")

    if file_count == 0:
        raise ValueError("The archive contains no usable project files.")


def _find_project_root(extraction_dir):
    entries = list(extraction_dir.iterdir())

    if len(entries) == 1 and entries[0].is_dir():
        return entries[0]

    return extraction_dir


@router.post("/api/projects/upload")
async def upload_project(file: UploadFile = File(...)):
    original_filename = Path(file.filename or "").name

    if not original_filename.lower().endswith(".zip"):
        raise HTTPException(
            status_code=400,
            detail="Please upload a .zip project archive.",
        )

    UPLOAD_DIR.mkdir(parents=True, exist_ok=True)

    project_id = str(uuid.uuid4())
    staging_dir = UPLOAD_DIR / f".staging-{project_id}"
    final_dir = UPLOAD_DIR / project_id
    archive_path = staging_dir / "upload.zip"

    staging_dir.mkdir(parents=True, exist_ok=False)

    try:
        digest = hashlib.sha256()
        total_bytes = 0

        with archive_path.open("wb") as output:
            while True:
                chunk = await file.read(1024 * 1024)

                if not chunk:
                    break

                total_bytes += len(chunk)

                if total_bytes > MAX_ARCHIVE_SIZE:
                    raise HTTPException(
                        status_code=413,
                        detail="ZIP uploads are limited to 25 MB.",
                    )

                digest.update(chunk)
                output.write(chunk)

        if total_bytes == 0:
            raise HTTPException(status_code=400, detail="The ZIP file is empty.")

        extraction_dir = staging_dir / "project"
        extraction_dir.mkdir()

        try:
            _extract_archive(archive_path, extraction_dir)
        except (ValueError, zipfile.BadZipFile, RuntimeError, OSError) as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

        project_root = _find_project_root(extraction_dir)
        readiness = _project_readiness(project_root)

        if not readiness["ready_for_local_analysis"]:
            raise HTTPException(
                status_code=422,
                detail={
                    "message": (
                        "This project is not yet compatible with DevGuardian's "
                        "current Python + pytest analysis."
                    ),
                    "readiness": readiness,
                },
            )

        archive_path.unlink(missing_ok=True)
        staging_dir.rename(final_dir)

        stored_project_root = (
            final_dir / "project" / project_root.name
            if project_root != extraction_dir
            else final_dir / "project"
        )

        connection = get_connection()

        try:
            connection.execute(
                """
                INSERT INTO uploaded_projects (
                    project_id,
                    original_filename,
                    project_name,
                    storage_path,
                    file_size,
                    sha256,
                    readiness_json,
                    status
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, 'uploaded')
                """,
                (
                    project_id,
                    original_filename,
                    Path(original_filename).stem,
                    str(stored_project_root),
                    total_bytes,
                    digest.hexdigest(),
                    json.dumps(readiness),
                ),
            )
            connection.commit()
        finally:
            connection.close()

        return {
            "success": True,
            "project_id": project_id,
            "project_name": Path(original_filename).stem,
            "filename": original_filename,
            "file_size": total_bytes,
            "status": "uploaded",
            "readiness": readiness,
            "message": (
                "Project uploaded and scanned. No project code was executed."
            ),
        }

    except HTTPException:
        shutil.rmtree(staging_dir, ignore_errors=True)
        raise

    except Exception as exc:
        shutil.rmtree(staging_dir, ignore_errors=True)
        shutil.rmtree(final_dir, ignore_errors=True)
        raise HTTPException(
            status_code=500,
            detail="The project upload could not be completed.",
        ) from exc

    finally:
        await file.close()
