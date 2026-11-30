
import base64
import binascii
import io
import os
import re
import zipfile
import stat
from pathlib import PurePosixPath
from pathlib import Path
from urllib.parse import quote

import requests
from dotenv import load_dotenv


BASE_DIR = Path(__file__).resolve().parent
load_dotenv(BASE_DIR / ".env")

BASE_URL = "https://api.github.com"
TIMEOUT = (10, 30)

MAX_ARCHIVE_BYTES = 25 * 1024 * 1024
MAX_FILE_BYTES = 5 * 1024 * 1024
MAX_TOTAL_LOG_BYTES = 10 * 1024 * 1024
MAX_LOG_EXCERPT = 12000
MAX_FILE_CONTENT_BYTES = 500 * 1024
MAX_COMMIT_FILES = 100

ANSI_PATTERN = re.compile(
    r"\x1B(?:[@-Z\\-_]|\[[0-?]*[ -/]*[@-~])"
)

SECRET_PATTERNS = [
    re.compile(r"ghp_[A-Za-z0-9]{20,100}"),
    re.compile(r"github_pat_[A-Za-z0-9_]{20,200}"),
    re.compile(r"gho_[A-Za-z0-9]{20,100}"),
    re.compile(r"ghs_[A-Za-z0-9]{20,100}"),
    re.compile(r"ghr_[A-Za-z0-9]{20,100}"),
    re.compile(r"sk-[A-Za-z0-9_-]{20,200}"),
    re.compile(
        r"(?i)\bBearer\s+[A-Za-z0-9._\-]{10,200}"
    ),
    re.compile(
        r"(?i)\b(API_KEY|SECRET_KEY|ACCESS_TOKEN|"
        r"GITHUB_TOKEN|OPENAI_API_KEY)\s*=\s*"
        r"['\"]?[^'\"\s]+"
    ),
    re.compile(
        r"(?i)(https?://)[^/\s:@]+:[^@\s/]+@"
    ),
]


class GitHubAPIError(Exception):
    """Raised when a GitHub API operation fails."""


def get_headers(token=None):
    token = token or os.getenv("GITHUB_TOKEN")
    headers = {
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
        "User-Agent": "DevGuardian",
    }

    # Public repositories, including the no-login demo, may be read anonymously.
    # Private repository operations still pass the authenticated user's token.
    if token:
        headers["Authorization"] = f"Bearer {token}"

    return headers


def _validate_repo(repo):
    if not isinstance(repo, str):
        raise GitHubAPIError("Repository must be a string.")

    parts = repo.strip().split("/")

    if len(parts) != 2 or not all(parts):
        raise GitHubAPIError(
            "Invalid repository format. Use owner/repo."
        )

    if any(part in {".", ".."} for part in parts):
        raise GitHubAPIError("Invalid repository name.")

    return "/".join(parts)


def _validate_run_id(run_id):
    try:
        value = int(run_id)
        if value <= 0:
            raise ValueError
        return str(value)
    except (TypeError, ValueError):
        raise GitHubAPIError(
            "Workflow run ID must be a positive number."
        )


def _request_json(url, params=None, access_token=None):
    try:
        response = requests.get(
            url,
            headers=get_headers(access_token),
            params=params,
            timeout=TIMEOUT,
        )
        response.raise_for_status()
        return response.json()

    except requests.exceptions.HTTPError as exc:
        status = (
            exc.response.status_code
            if exc.response is not None
            else "unknown"
        )
        raise GitHubAPIError(
            f"GitHub API returned HTTP {status}."
        ) from exc

    except requests.exceptions.RequestException as exc:
        raise GitHubAPIError(
            f"GitHub request failed: {exc}"
        ) from exc

    except ValueError as exc:
        raise GitHubAPIError(
            "GitHub returned invalid JSON."
        ) from exc


def get_repository_info(repo, access_token=None):
    repo = _validate_repo(repo)
    return _request_json(
        f"{BASE_URL}/repos/{repo}",
        access_token=access_token,
    )


def get_repository_commit(repo, branch, access_token=None):
    from urllib.parse import quote

    repo = _validate_repo(repo)

    if (
        not isinstance(branch, str)
        or not branch.strip()
        or len(branch) > 255
    ):
        raise GitHubAPIError("Invalid repository branch.")

    encoded_branch = quote(branch.strip(), safe="")
    result = _request_json(
        f"{BASE_URL}/repos/{repo}/commits/{encoded_branch}",
        access_token=access_token,
    )

    commit = result.get("sha")

    if not isinstance(commit, str) or not re.fullmatch(
        r"[0-9a-fA-F]{40}", commit
    ):
        raise GitHubAPIError("GitHub did not return a valid commit SHA.")

    return commit


def get_latest_commits(repo, limit=5):
    repo = _validate_repo(repo)
    limit = max(1, min(int(limit), 100))

    return _request_json(
        f"{BASE_URL}/repos/{repo}/commits",
        params={"per_page": limit},
    )


def get_workflow_runs(repo, limit=10):
    repo = _validate_repo(repo)
    limit = max(1, min(int(limit), 100))

    result = _request_json(
        f"{BASE_URL}/repos/{repo}/actions/runs",
        params={"per_page": limit},
    )

    return result.get("workflow_runs", [])


def get_workflow_run(repo, run_id, access_token=None):
    repo = _validate_repo(repo)
    run_id = _validate_run_id(run_id)

    return _request_json(
        f"{BASE_URL}/repos/{repo}/actions/runs/{run_id}",
        access_token=access_token,
    )


def get_workflow_jobs(repo, run_id, access_token=None):
    repo = _validate_repo(repo)
    run_id = _validate_run_id(run_id)

    result = _request_json(
        f"{BASE_URL}/repos/{repo}/actions/runs/{run_id}/jobs",
        params={"per_page": 100},
        access_token=access_token,
    )

    return result.get("jobs", [])


def _strip_ansi(text):
    return ANSI_PATTERN.sub("", text)


def _redact(text):
    if not isinstance(text, str):
        return text

    for pattern in SECRET_PATTERNS:
        text = pattern.sub("[REDACTED]", text)

    return text


def get_workflow_logs(repo, run_id, access_token=None):
    """Download and safely extract GitHub Actions log archives."""
    repo = _validate_repo(repo)
    run_id = _validate_run_id(run_id)

    url = (
        f"{BASE_URL}/repos/{repo}/actions/"
        f"runs/{run_id}/logs"
    )

    extracted_files = []
    archive_bytes = 0
    total_extracted = 0

    try:
        with requests.get(
            url,
            headers=get_headers(access_token),
            timeout=TIMEOUT,
            allow_redirects=True,
            stream=True,
        ) as response:
            response.raise_for_status()

            content = bytearray()

            for chunk in response.iter_content(
                chunk_size=65536
            ):
                if not chunk:
                    continue

                content.extend(chunk)

                if len(content) > MAX_ARCHIVE_BYTES:
                    raise GitHubAPIError(
                        "Log archive exceeds the size limit."
                    )

            archive_bytes = len(content)

        with zipfile.ZipFile(io.BytesIO(content)) as archive:
            seen_names = set()

            for info in archive.infolist():
                if info.is_dir():
                    continue

                if info.flag_bits & 0x1:
                    continue

                if info.filename in seen_names:
                    continue

                seen_names.add(info.filename)

                if info.file_size > MAX_FILE_BYTES:
                    continue

                if (
                    total_extracted + info.file_size
                    > MAX_TOTAL_LOG_BYTES
                ):
                    break

                try:
                    with archive.open(info) as file:
                        raw = file.read(MAX_FILE_BYTES + 1)

                    if len(raw) > MAX_FILE_BYTES:
                        continue

                    text = raw.decode(
                        "utf-8",
                        errors="replace",
                    )

                    text = _strip_ansi(text)
                    text = _redact(text)

                    total_extracted += len(raw)

                    extracted_files.append({
                        "filename": info.filename,
                        "content": text,
                    })

                except (
                    OSError,
                    RuntimeError,
                    zipfile.BadZipFile,
                ):
                    continue

        if not extracted_files:
            raise GitHubAPIError(
                "The GitHub log archive contained no readable files."
            )

        combined_log = "\n\n".join(
            f"--- {item['filename']} ---\n{item['content']}"
            for item in extracted_files
        )

        combined_log = combined_log[-MAX_TOTAL_LOG_BYTES:]

        return {
            "available": True,
            "archive_bytes": archive_bytes,
            "file_count": len(extracted_files),
            "files": extracted_files,
            "combined_log": combined_log,
        }

    except zipfile.BadZipFile as exc:
        raise GitHubAPIError(
            "GitHub returned an invalid ZIP archive."
        ) from exc

    except requests.exceptions.HTTPError as exc:
        status = (
            exc.response.status_code
            if exc.response is not None
            else "unknown"
        )
        raise GitHubAPIError(
            f"Failed to download workflow logs. HTTP {status}."
        ) from exc

    except requests.exceptions.RequestException as exc:
        raise GitHubAPIError(
            f"Could not retrieve workflow logs: {exc}"
        ) from exc


def analyze_log_text(log_text):
    """Find likely errors and failed tests in workflow logs."""
    if not log_text:
        return {
            "total_lines": 0,
            "failure_matches": [],
            "failed_tests": [],
            "log_excerpt": "",
        }

    log_text = _redact(_strip_ansi(log_text))
    lines = log_text.splitlines()

    failure_patterns = [
        re.compile(r"\bFAILED\s+.+", re.IGNORECASE),
        re.compile(r"\bERROR\s+.+", re.IGNORECASE),
        re.compile(r"AssertionError:.+", re.IGNORECASE),
        re.compile(r"TypeError:.+", re.IGNORECASE),
        re.compile(r"NameError:.+", re.IGNORECASE),
        re.compile(r"ImportError:.+", re.IGNORECASE),
        re.compile(
            r"ModuleNotFoundError:.+",
            re.IGNORECASE,
        ),
        re.compile(r"Exception:.+", re.IGNORECASE),
    ]

    matched_lines = []

    for index, line in enumerate(lines, start=1):
        for pattern in failure_patterns:
            if pattern.search(line):
                matched_lines.append({
                    "line_number": index,
                    "text": line.strip()[:1000],
                })
                break

    failed_tests = []

    for line in lines:
        match = re.search(
            r"\bFAILED\s+([^\s]+)",
            line,
            re.IGNORECASE,
        )

        if match:
            failed_tests.append(match.group(1))

    failed_tests = list(dict.fromkeys(failed_tests))

    return {
        "total_lines": len(lines),
        "failure_matches": matched_lines[:50],
        "failed_tests": failed_tests,
        "log_excerpt": log_text[-MAX_LOG_EXCERPT:],
    }


def get_commit_details(repo, commit_sha):
    repo = _validate_repo(repo)

    if (
        not isinstance(commit_sha, str)
        or not re.fullmatch(
            r"[0-9a-fA-F]{7,64}",
            commit_sha,
        )
    ):
        raise GitHubAPIError("Invalid commit SHA.")

    data = _request_json(
        f"{BASE_URL}/repos/{repo}/commits/{commit_sha}"
    )

    files = []

    for item in data.get("files", [])[:MAX_COMMIT_FILES]:
        files.append({
            "filename": item.get("filename"),
            "status": item.get("status"),
            "additions": item.get("additions"),
            "deletions": item.get("deletions"),
            "changes": item.get("changes"),
            "patch": _redact(item.get("patch") or ""),
        })

    return {
        "sha": data.get("sha"),
        "message": _redact(
            data.get("commit", {}).get("message", "")
        ),
        "files": files,
    }


def get_file_content(repo, path, ref):
    """Retrieve and decode a repository file at a branch or commit."""
    repo = _validate_repo(repo)

    if (
        not isinstance(path, str)
        or not path
        or path.startswith("/")
        or "\\" in path
        or any(part in {".", ".."} for part in path.split("/"))
    ):
        raise GitHubAPIError("Invalid repository file path.")

    if not isinstance(ref, str) or not ref.strip():
        raise GitHubAPIError("A branch or commit ref is required.")

    encoded_path = quote(path, safe="/")

    result = _request_json(
        f"{BASE_URL}/repos/{repo}/contents/{encoded_path}",
        params={"ref": ref},
    )

    if not isinstance(result, dict):
        raise GitHubAPIError(
            "The requested path is not a single file."
        )

    if result.get("encoding") != "base64":
        raise GitHubAPIError(
            "GitHub did not return base64 file content."
        )

    content = result.get("content")

    if not content:
        return ""

    try:
        decoded = base64.b64decode(
            content,
            validate=False,
        )
    except (ValueError, binascii.Error) as exc:
        raise GitHubAPIError(
            "Could not decode repository file content."
        ) from exc

    if len(decoded) > MAX_FILE_CONTENT_BYTES:
        raise GitHubAPIError(
            "File content exceeds the 500 KB limit."
        )

    text = decoded.decode("utf-8", errors="replace")
    return _redact(text)


def investigate_workflow_run(repo, run_id, access_token=None):
    repo = _validate_repo(repo)

    run = get_workflow_run(repo, run_id, access_token)
    jobs = get_workflow_jobs(repo, run_id, access_token)

    failed_jobs = [
        {
            "job_name": job.get("name"),
            "job_url": job.get("html_url"),
            "failed_steps": [
                {
                    "name": step.get("name"),
                    "number": step.get("number"),
                    "conclusion": step.get("conclusion"),
                }
                for step in job.get("steps", [])
                if step.get("conclusion") == "failure"
            ],
            "started_at": job.get("started_at"),
            "completed_at": job.get("completed_at"),
        }
        for job in jobs
        if job.get("conclusion") == "failure"
    ]

    log_analysis = None

    if run.get("conclusion") == "failure":
        log_data = get_workflow_logs(repo, run_id, access_token)

        log_analysis = analyze_log_text(
            log_data["combined_log"]
        )

        log_analysis["files"] = [
            {
                "filename": item["filename"],
                "content": item["content"][-MAX_LOG_EXCERPT:],
            }
            for item in log_data["files"]
        ]

        log_analysis["archive_bytes"] = (
            log_data["archive_bytes"]
        )
        log_analysis["file_count"] = (
            log_data["file_count"]
        )

    commit_data = None
    commit_sha = run.get("head_sha")

    if commit_sha:
        try:
            commit_data = get_commit_details(
                repo,
                commit_sha,
            )
        except GitHubAPIError as exc:
            commit_data = {
                "sha": commit_sha,
                "files": [],
                "warning": str(exc),
            }

    return {
        "repository": repo,
        "run": {
            "id": run.get("id"),
            "name": run.get("name"),
            "status": run.get("status"),
            "conclusion": run.get("conclusion"),
            "branch": run.get("head_branch"),
            "commit_sha": commit_sha,
            "url": run.get("html_url"),
            "created_at": run.get("created_at"),
        },
        "total_jobs": len(jobs),
        "failed_jobs": failed_jobs,
        "logs": log_analysis,
        "commit": commit_data,
        "investigation_status": (
            "failure_detected"
            if failed_jobs
            else "no_failed_jobs_found"
        ),
        "next_step": (
            "Analyze failure logs and changed files to generate a repair."
            if failed_jobs
            else "No failed job was found."
        ),
    }

def download_repository_snapshot(repo, commit_sha, destination, access_token=None):
    """
    Download and safely extract a repository ZIP at an exact commit SHA.

    The GitHub token stays on the host and is never passed to Docker.
    Returns the extracted repository root directory.
    """
    repo = _validate_repo(repo)

    if (
        not isinstance(commit_sha, str)
        or not re.fullmatch(r"[0-9a-fA-F]{7,64}", commit_sha)
    ):
        raise GitHubAPIError("Invalid commit SHA.")

    destination = Path(destination).resolve()

    if destination.exists() and any(destination.iterdir()):
        raise GitHubAPIError(
            "Snapshot destination must be empty."
        )

    destination.mkdir(parents=True, exist_ok=True)

    url = f"{BASE_URL}/repos/{repo}/zipball/{commit_sha}"

    max_archive_bytes = 100 * 1024 * 1024
    max_extracted_bytes = 500 * 1024 * 1024
    max_files = 10000

    try:
        archive_content = bytearray()

        with requests.get(
            url,
            headers=get_headers(access_token),
            timeout=TIMEOUT,
            allow_redirects=True,
            stream=True,
        ) as response:
            response.raise_for_status()

            for chunk in response.iter_content(chunk_size=65536):
                if not chunk:
                    continue

                archive_content.extend(chunk)

                if len(archive_content) > max_archive_bytes:
                    raise GitHubAPIError(
                        "Repository archive exceeds the 100 MB limit."
                    )

        with zipfile.ZipFile(io.BytesIO(archive_content)) as archive:
            entries = archive.infolist()

            if not entries:
                raise GitHubAPIError(
                    "Repository archive is empty."
                )

            extracted_bytes = 0
            extracted_files = 0
            root_name = None

            for info in entries:
                if info.filename.startswith("/") or "\\" in info.filename:
                    raise GitHubAPIError(
                        "Unsafe path found in repository archive."
                    )

                member_path = PurePosixPath(info.filename)

                if (
                    not member_path.parts
                    or any(part in {"", ".", ".."} for part in member_path.parts)
                ):
                    raise GitHubAPIError(
                        "Invalid path found in repository archive."
                    )

                if root_name is None:
                    root_name = member_path.parts[0]

                if member_path.parts[0] != root_name:
                    raise GitHubAPIError(
                        "Unexpected archive directory structure."
                    )

                if len(member_path.parts) < 2:
                    continue

                relative_parts = member_path.parts[1:]

                if not relative_parts:
                    continue

                if info.is_dir():
                    continue

                unix_mode = info.external_attr >> 16

                if stat.S_ISLNK(unix_mode):
                    raise GitHubAPIError(
                        "Symbolic links are not allowed in repository archives."
                    )

                if extracted_files >= max_files:
                    raise GitHubAPIError(
                        "Repository archive contains too many files."
                    )

                if info.file_size < 0:
                    raise GitHubAPIError(
                        "Invalid file size in repository archive."
                    )

                extracted_bytes += info.file_size

                if extracted_bytes > max_extracted_bytes:
                    raise GitHubAPIError(
                        "Extracted repository exceeds the 500 MB limit."
                    )

                target = destination.joinpath(*relative_parts).resolve()

                if not target.is_relative_to(destination):
                    raise GitHubAPIError(
                        "Archive path escapes the snapshot directory."
                    )

                target.parent.mkdir(parents=True, exist_ok=True)

                written = 0

                with archive.open(info) as source:
                    with target.open("xb") as output:
                        while True:
                            chunk = source.read(65536)

                            if not chunk:
                                break

                            written += len(chunk)

                            if written > info.file_size:
                                raise GitHubAPIError(
                                    "Archive file exceeded its declared size."
                                )

                            output.write(chunk)

                if written != info.file_size:
                    raise GitHubAPIError(
                        "Incomplete file in repository archive."
                    )

                extracted_files += 1

        if extracted_files == 0:
            raise GitHubAPIError(
                "Repository archive contained no files."
            )

        return str(destination)

    except zipfile.BadZipFile as exc:
        raise GitHubAPIError(
            "GitHub returned an invalid repository ZIP archive."
        ) from exc

    except requests.exceptions.HTTPError as exc:
        status = (
            exc.response.status_code
            if exc.response is not None
            else "unknown"
        )

        raise GitHubAPIError(
            f"Repository download failed. GitHub HTTP {status}."
        ) from exc

    except requests.exceptions.RequestException as exc:
        raise GitHubAPIError(
            f"Could not download repository snapshot: {exc}"
        ) from exc
