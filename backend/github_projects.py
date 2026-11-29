import hashlib
import json
import shutil
import uuid

from pathlib import Path

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

from database import get_connection
from github_auth import _get_session, _get_access_token
from github_service import (
    GitHubAPIError,
    get_repository_info,
    get_repository_commit,
    download_repository_snapshot,
)
from project_uploads import (
    UPLOAD_DIR,
    MAX_EXTRACTED_SIZE,
    MAX_FILE_SIZE,
    MAX_FILES,
    _project_readiness,
    _is_blocked_file,
    IGNORED_PARTS,
)


router = APIRouter()


class GitHubImportRequest(BaseModel):
    full_name: str = Field(min_length=3, max_length=255)
    branch: str = Field(min_length=1, max_length=255)


def _prepare_repository(project_path):
    """Remove unnecessary directories and validate imported files."""

    file_count = 0
    total_size = 0

    for path in list(project_path.rglob("*")):
        if not path.exists():
            continue

        if path.is_symlink():
            raise ValueError("Repository contains an unsupported symbolic link.")

        if path.is_dir() and path.name in IGNORED_PARTS:
            shutil.rmtree(path, ignore_errors=True)
            continue

        if not path.is_file():
            continue

        if _is_blocked_file(path.name):
            raise ValueError(
                f"Repository contains a credential-like file: {path.name}"
            )

        file_count += 1
        file_size = path.stat().st_size

        if file_count > MAX_FILES:
            raise ValueError("Repository contains too many files.")

        if file_size > MAX_FILE_SIZE:
            raise ValueError(f"Repository file is too large: {path.name}")

        total_size += file_size

        if total_size > MAX_EXTRACTED_SIZE:
            raise ValueError("Repository exceeds the maximum extracted size.")

    return _project_readiness(project_path)


def _project_digest(project_path):
    digest = hashlib.sha256()
    total_size = 0

    for path in sorted(project_path.rglob("*")):
        if not path.is_file():
            continue

        relative = path.relative_to(project_path).as_posix()
        digest.update(relative.encode("utf-8"))

        with path.open("rb") as source:
            while True:
                chunk = source.read(1024 * 1024)
                if not chunk:
                    break

                digest.update(chunk)
                total_size += len(chunk)

    return digest.hexdigest(), total_size


@router.post("/api/github/import")
def import_github_repository(
    payload: GitHubImportRequest,
    request: Request,
):
    """Import a repository accessible to the currently connected user."""

    account = _get_session(request)
    access_token = _get_access_token(account)

    if not access_token:
        raise HTTPException(
            status_code=401,
            detail="GitHub authentication is required.",
        )

    project_id = str(uuid.uuid4())
    staging_dir = UPLOAD_DIR / f".staging-{project_id}"
    final_dir = UPLOAD_DIR / project_id
    project_path = staging_dir / "project"

    try:
        UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
        project_path.mkdir(parents=True, exist_ok=True)

        repository = get_repository_info(
            payload.full_name,
            access_token=access_token,
        )

        commit_sha = get_repository_commit(
            payload.full_name,
            payload.branch,
            access_token=access_token,
        )

        download_repository_snapshot(
            payload.full_name,
            commit_sha,
            project_path,
            access_token=access_token,
        )

        readiness = _prepare_repository(project_path)

        if not readiness["ready_for_local_analysis"]:
            raise HTTPException(
                status_code=422,
                detail={
                    "message": (
                        "This repository is not compatible with "
                        "DevGuardian's current Python + pytest analysis."
                    ),
                    "readiness": readiness,
                },
            )

        digest, total_size = _project_digest(project_path)

        project_name = repository.get("name") or payload.full_name.split("/")[-1]
        original_filename = f"{project_name}.github"

        staging_dir.rename(final_dir)
        stored_project_root = final_dir / "project"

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
                    status,
                    owner_account_id
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, 'uploaded', ?)
                """,
                (
                    project_id,
                    original_filename,
                    project_name,
                    str(stored_project_root),
                    total_size,
                    digest,
                    json.dumps(readiness),
                    account["github_account_id"],
                ),
            )
            connection.commit()
        finally:
            connection.close()

        return {
            "success": True,
            "project_id": project_id,
            "project_name": project_name,
            "full_name": payload.full_name,
            "branch": payload.branch,
            "commit_sha": commit_sha,
            "file_size": total_size,
            "status": "uploaded",
            "readiness": readiness,
            "message": "GitHub repository imported successfully.",
        }

    except HTTPException:
        shutil.rmtree(staging_dir, ignore_errors=True)
        shutil.rmtree(final_dir, ignore_errors=True)
        raise

    except GitHubAPIError as exc:
        shutil.rmtree(staging_dir, ignore_errors=True)
        shutil.rmtree(final_dir, ignore_errors=True)
        raise HTTPException(
            status_code=502,
            detail=f"GitHub repository import failed: {exc}",
        ) from exc

    except Exception as exc:
        shutil.rmtree(staging_dir, ignore_errors=True)
        shutil.rmtree(final_dir, ignore_errors=True)
        raise HTTPException(
            status_code=500,
            detail="The GitHub repository could not be imported.",
        ) from exc