
import difflib
import os
import re
import shutil
import subprocess
import sys
import tempfile
import uuid

from pathlib import Path, PurePosixPath


DOCKER_IMAGE_BASE = "devguardian-pytest"
DEFAULT_TIMEOUT = 300
BUILD_TIMEOUT = 600

MAX_MEMORY = "1g"
MAX_CPUS = "1.0"
MAX_PIDS = "128"


class DockerRunnerError(Exception):
    pass


def _run_command(command, timeout, cwd=None, env=None):
    try:
        result = subprocess.run(
            command,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            check=False,
            cwd=cwd,
            env=env if env is not None else {
                **os.environ,
                "DOCKER_BUILDKIT": "1",
            },
        )

        return {
            "returncode": result.returncode,
            "stdout": result.stdout or "",
            "stderr": result.stderr or "",
            "timed_out": False,
        }

    except subprocess.TimeoutExpired as exc:
        stdout = exc.stdout or ""
        stderr = exc.stderr or ""

        if isinstance(stdout, bytes):
            stdout = stdout.decode("utf-8", errors="replace")

        if isinstance(stderr, bytes):
            stderr = stderr.decode("utf-8", errors="replace")

        return {
            "returncode": -1,
            "stdout": stdout,
            "stderr": stderr + "\nCommand timed out.",
            "timed_out": True,
        }

    except FileNotFoundError as exc:
        raise DockerRunnerError(
            "Required command was not found."
        ) from exc


def _check_docker():
    result = _run_command(
        ["docker", "info"],
        timeout=30,
    )

    if result["returncode"] != 0:
        raise DockerRunnerError(
            "Docker is not available or its daemon is not running.\n"
            + result["stderr"][-3000:]
        )


def _validate_repo_path(repo_path):
    root = Path(repo_path).resolve()

    if not root.exists() or not root.is_dir():
        raise DockerRunnerError(
            f"Repository directory does not exist: {root}"
        )

    if not any(root.iterdir()):
        raise DockerRunnerError(
            "Repository directory is empty."
        )

    return root


def _validate_relative_file(file_path):
    if not isinstance(file_path, str) or not file_path.strip():
        raise DockerRunnerError("Invalid patch file path.")

    normalized = file_path.replace("\\", "/")
    relative = PurePosixPath(normalized)

    if (
        relative.is_absolute()
        or ".." in relative.parts
        or not relative.parts
        or ":" in normalized
    ):
        raise DockerRunnerError(
            "Patch path must be a safe repository-relative path."
        )

    return relative


def _copy_repository(source, destination):
    ignored = shutil.ignore_patterns(
        ".git",
        ".venv",
        "venv",
        "__pycache__",
        ".pytest_cache",
        ".mypy_cache",
        ".tox",
        "node_modules",
        "dist",
        "build",
        ".env",
        ".env.*",
        "*.pyc",
    )

    shutil.copytree(
        source,
        destination,
        ignore=ignored,
    )


def _build_test_image(repo_root, image_name, timeout):
    """
    Build the isolated Python test image using Docker Buildx.
    """

    build_dir = Path(tempfile.mkdtemp(prefix="devguardian-build-"))

    try:
        requirements = Path(repo_root) / "requirements.txt"

        if requirements.is_file():
            shutil.copy2(requirements, build_dir / "requirements.txt")
        else:
            (build_dir / "requirements.txt").write_text("", encoding="utf-8")

        dockerfile = """FROM python:3.12-slim

WORKDIR /workspace

COPY requirements.txt /tmp/requirements.txt

RUN python -m pip install --no-cache-dir pytest \
    && if [ -s /tmp/requirements.txt ]; then \
        python -m pip install --no-cache-dir -r /tmp/requirements.txt; \
    fi

ENV PYTHONDONTWRITEBYTECODE=1
ENV PYTHONUNBUFFERED=1
ENV HOME=/tmp

CMD ["python", "-m", "pytest", "-q"]
"""

        (build_dir / "Dockerfile").write_text(dockerfile, encoding="utf-8")

        result = _run_command(
            [
                "docker",
                "buildx",
                "build",
                "--load",
                "--progress",
                "plain",
                "--tag",
                image_name,
                str(build_dir),
            ],
            timeout=timeout,
        )

        if result["returncode"] != 0:
            raise DockerRunnerError(
                "Docker Buildx image build failed.\n"
                + result["stdout"][-5000:]
                + "\n"
                + result["stderr"][-5000:]
            )

    finally:
        shutil.rmtree(build_dir, ignore_errors=True)


def _run_pytest_in_docker(
    image_name,
    repo_path,
    test_command=None,
    timeout=DEFAULT_TIMEOUT,
):
    """
    Run pytest in a restricted container.

    The repository is the only writable host mount.
    Network access, Linux capabilities and container privilege
    escalation are disabled.
    """

    repo_path = Path(repo_path).resolve()

    command = test_command or [
        "python",
        "-m",
        "pytest",
        "-q",
    ]

    if isinstance(command, str):
        raise DockerRunnerError(
            "test_command must be a list of arguments, not a shell string."
        )

    docker_command = [
        "docker",
        "run",
        "--rm",
        "--network",
        "none",
        "--memory",
        MAX_MEMORY,
        "--cpus",
        MAX_CPUS,
        "--pids-limit",
        MAX_PIDS,
        "--read-only",
        "--tmpfs",
        "/tmp:rw,noexec,nosuid,size=256m",
        "--cap-drop",
        "ALL",
        "--security-opt",
        "no-new-privileges",
        "--workdir",
        "/workspace",
        "--mount",
        f"type=bind,source={repo_path},target=/workspace",
        image_name,
        *command,
    ]

    result = _run_command(
        docker_command,
        timeout=timeout,
    )

    output = (
        result["stdout"]
        + "\n"
        + result["stderr"]
    ).strip()

    return {
        "returncode": result["returncode"],
        "passed": result["returncode"] == 0,
        "timed_out": result["timed_out"],
        "logs": output[-20000:],
        "summary": _extract_test_summary(output),
    }


def _extract_test_summary(output):
    """Extract pytest pass/fail/error/skip counts from terminal output."""

    summary = {
        "passed": 0,
        "failed": 0,
        "errors": 0,
        "skipped": 0,
        "warnings": 0,
        "raw": "",
    }

    patterns = {
        "passed": r"(\d+)\s+passed",
        "failed": r"(\d+)\s+failed",
        "errors": r"(\d+)\s+errors?",
        "skipped": r"(\d+)\s+skipped",
        "warnings": r"(\d+)\s+warnings?",
    }

    summary_lines = [
        line.strip()
        for line in output.splitlines()
        if re.search(
            r"\b(passed|failed|errors?|skipped|warnings?)\b",
            line,
            re.IGNORECASE,
        )
    ]

    summary["raw"] = (
        summary_lines[-1][:1000]
        if summary_lines
        else "No pytest summary was detected."
    )

    for key, pattern in patterns.items():
        matches = re.findall(pattern, output, re.IGNORECASE)

        if matches:
            summary[key] = int(matches[-1])

    return summary



def _run_pytest_subprocess(
    repo_path,
    test_command=None,
    timeout=DEFAULT_TIMEOUT,
):
    """
    Execute pytest in a temporary repository copy without Docker.
    """

    repo_path = Path(repo_path).resolve()
    deps = repo_path.parent / f"{repo_path.name}_deps"

    env = {
        **os.environ,
        "PYTHONDONTWRITEBYTECODE": "1",
        "PYTHONPATH": str(deps),
    }

    requirements = repo_path / "requirements.txt"

    if (
        requirements.is_file()
        and requirements.read_text(encoding="utf-8").strip()
    ):
        install = _run_command(
            [
                sys.executable,
                "-m",
                "pip",
                "install",
                "--quiet",
                "--target",
                str(deps),
                "-r",
                str(requirements),
            ],
            timeout=BUILD_TIMEOUT,
            env=env,
        )

        if install["returncode"] != 0:
            raise DockerRunnerError(
                "Subprocess dependency installation failed.\n"
                + install["stderr"][-3000:]
            )

    command = test_command or [
        sys.executable,
        "-m",
        "pytest",
        "-q",
    ]

    result = _run_command(
        command,
        timeout=timeout,
        cwd=repo_path,
        env=env,
    )

    output = (
        result["stdout"] + "\n" + result["stderr"]
    ).strip()

    return {
        "returncode": result["returncode"],
        "passed": result["returncode"] == 0,
        "timed_out": result["timed_out"],
        "logs": output[-20000:],
        "summary": _extract_test_summary(output),
    }


def _make_unified_diff(filename, original, patched):
    diff = difflib.unified_diff(
        original.splitlines(keepends=True),
        patched.splitlines(keepends=True),
        fromfile=f"a/{filename}",
        tofile=f"b/{filename}",
    )

    return "".join(diff)


def verify_patch(
    repo_path,
    file_path,
    patched_content,
    test_command=None,
    timeout=DEFAULT_TIMEOUT,
):
    """Verify a proposed patch using Docker or subprocess."""

    if not isinstance(patched_content, str):
        raise DockerRunnerError("patched_content must be a string.")

    source_root = _validate_repo_path(repo_path)
    relative_path = _validate_relative_file(file_path)

    original_file = source_root.joinpath(*relative_path.parts).resolve()

    if not original_file.is_relative_to(source_root):
        raise DockerRunnerError("Patch file resolves outside the repository.")

    if original_file.is_symlink() or not original_file.is_file():
        raise DockerRunnerError("Patch target must be an existing regular file.")

    original_content = original_file.read_text(encoding="utf-8")

    if original_content == patched_content:
        raise DockerRunnerError("The proposed patch does not change the file.")

    image_name = f"{DOCKER_IMAGE_BASE}:{uuid.uuid4().hex[:12]}"

    with tempfile.TemporaryDirectory(prefix="devguardian-run-") as temporary_directory:
        temporary_root = Path(temporary_directory)
        baseline_root = temporary_root / "baseline"
        patched_root = temporary_root / "patched"

        _copy_repository(source_root, baseline_root)
        _copy_repository(source_root, patched_root)

        patched_file = patched_root.joinpath(*relative_path.parts)

        if patched_file.is_symlink():
            raise DockerRunnerError("Patch target cannot be a symbolic link.")

        patched_file.write_text(patched_content, encoding="utf-8")

        patch_diff = _make_unified_diff(
            relative_path.as_posix(),
            original_content,
            patched_content,
        )

        requested_runner = os.getenv(
            "DEVGUARDIAN_RUNNER", "docker"
        ).strip().lower()

        if requested_runner != "docker":
            raise DockerRunnerError('Only Docker execution is permitted. Set DEVGUARDIAN_RUNNER=docker.')
        use_docker = True

        if use_docker:
            try:
                _check_docker()
            except DockerRunnerError:
                raise

        if use_docker:
            runner = "docker"

            try:
                _build_test_image(source_root, image_name, BUILD_TIMEOUT)

                baseline = _run_pytest_in_docker(
                    image_name,
                    baseline_root,
                    test_command=test_command,
                    timeout=timeout,
                )

                after = _run_pytest_in_docker(
                    image_name,
                    patched_root,
                    test_command=test_command,
                    timeout=timeout,
                )

            finally:
                _run_command(
                    ["docker", "image", "rm", "--force", image_name],
                    timeout=30,
                )

        else:
            runner = "subprocess"

            baseline = _run_pytest_subprocess(
                baseline_root,
                test_command=test_command,
                timeout=timeout,
            )

            after = _run_pytest_subprocess(
                patched_root,
                test_command=test_command,
                timeout=timeout,
            )

        if baseline["returncode"] == 0:
            status = "baseline_already_passing"
        elif after["returncode"] == 0:
            status = "recovered"
        else:
            status = "needs_human_review"

        return {
            "status": status,
            "runner": runner,
            "baseline": baseline,
            "after": after,
            "patch_diff": patch_diff,
            "file_path": relative_path.as_posix(),
            "image": image_name if runner == "docker" else None,
        }


def run_baseline_tests(
    repo_path,
    test_command=None,
    timeout=DEFAULT_TIMEOUT,
):
    """Run baseline tests using Docker or subprocess."""

    source_root = _validate_repo_path(repo_path)

    image_name = (
        f"{DOCKER_IMAGE_BASE}:baseline-{uuid.uuid4().hex[:12]}"
    )

    with tempfile.TemporaryDirectory(
        prefix="devguardian-baseline-"
    ) as temporary_directory:

        baseline_root = Path(temporary_directory) / "repository"
        _copy_repository(source_root, baseline_root)

        requested_runner = os.getenv(
            "DEVGUARDIAN_RUNNER", "docker"
        ).strip().lower()

        if requested_runner != "docker":
            raise DockerRunnerError('Only Docker execution is permitted. Set DEVGUARDIAN_RUNNER=docker.')
        use_docker = True

        if use_docker:
            try:
                _check_docker()
            except DockerRunnerError:
                raise

        if use_docker:
            runner = "docker"

            try:
                _build_test_image(
                    source_root,
                    image_name,
                    BUILD_TIMEOUT,
                )

                result = _run_pytest_in_docker(
                    image_name,
                    baseline_root,
                    test_command=test_command,
                    timeout=timeout,
                )

            finally:
                _run_command(
                    ["docker", "image", "rm", "--force", image_name],
                    timeout=30,
                )

        else:
            runner = "subprocess"

            result = _run_pytest_subprocess(
                baseline_root,
                test_command=test_command,
                timeout=timeout,
            )

        result["runner"] = runner
        return result


