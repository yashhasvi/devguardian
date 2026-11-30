
import os
import re
import hmac
import hashlib
import difflib
import tempfile
from pathlib import Path

from contextlib import asynccontextmanager

from fastapi import (
    BackgroundTasks,
    FastAPI,
    HTTPException,
    Request,
)
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field, HttpUrl

from database import (
    initialize_database,
    initialize_project_analysis_tables,
    add_repository,
    get_repositories,
    save_workflow_run,
    get_workflow_run_record,
    create_agent_execution,
    add_failure,
    add_timeline_event,
    update_agent_execution,
    claim_workflow_run,
    get_saved_run_result,
    get_uploaded_project,
    create_project_analysis,
    add_project_analysis_event,
    update_project_analysis,
    get_project_analysis,
)

from github_service import (
    GitHubAPIError,
    MAX_LOG_EXCERPT,
    get_repository_info,
    get_latest_commits,
    get_workflow_runs,
    get_workflow_run,
    investigate_workflow_run,
    download_repository_snapshot,
)

from log_tool import extract_pytest_failures
from agent_fixer import generate_repair
from docker_runner import DockerRunnerError, verify_patch, run_baseline_tests
from github_projects import router as github_projects_router


@asynccontextmanager
async def lifespan(app: FastAPI):
    initialize_database()
    initialize_project_analysis_tables()
    yield


app = FastAPI(
    title="DevGuardian API",
    description="GitHub CI failure investigation platform",
    version="3.0.0",
    lifespan=lifespan,
)

app.include_router(github_projects_router)

from github_auth import router as github_auth_router
from github_auth import _get_session, _get_access_token
app.include_router(github_auth_router)

from project_uploads import router as project_upload_router

app.include_router(project_upload_router)

app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://localhost:5173",
        "http://127.0.0.1:5173",
        "https://devvguardian.netlify.app",
    ],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


class RepositoryCreate(BaseModel):
    full_name: str = Field(min_length=3, max_length=200)
    url: HttpUrl


@app.get("/")
def root():
    return {
        "message": "Welcome to DevGuardian API",
        "status": "running",
        "version": "3.0.0",
    }


@app.get("/health")
def health():
    return {
        "status": "healthy",
        "service": "DevGuardian Backend",
    }


@app.post("/api/repositories")
def register_repository(data: RepositoryCreate):
    full_name = data.full_name.strip()

    if full_name.count("/") != 1:
        raise HTTPException(
            status_code=400,
            detail="Repository must use owner/repository format.",
        )

    try:
        repository = add_repository(
            full_name,
            str(data.url),
        )

        return {
            "message": "Repository registered successfully",
            "repository": repository,
        }

    except ValueError as exc:
        raise HTTPException(
            status_code=409,
            detail=str(exc),
        ) from exc


@app.post("/api/demo/analyze", status_code=202)
def start_demo_analysis(background_tasks: BackgroundTasks):
    """Queue the known public demo workflow for a real investigation."""
    repository = "yashhasvi/devguardian-demo"

    try:
        recent_runs = get_workflow_runs(repository, limit=50)
        failed_runs = [
            run for run in recent_runs
            if run.get("status") == "completed"
            and run.get("conclusion") == "failure"
        ]
        # Prefer the newest real failed run. Keep the known demo run as a
        # fallback so the public demo remains explorable if the repository's
        # most recent CI run happens to be green.
        if failed_runs:
            run_data = failed_runs[0]
        else:
            fallback_run_id = 45779031691
            try:
                run_data = get_workflow_run(repository, fallback_run_id)
            except GitHubAPIError as exc:
                raise HTTPException(
                    status_code=404,
                    detail="No accessible failed workflow run is available for the public demo.",
                ) from exc
            if run_data.get("conclusion") != "failure":
                raise HTTPException(
                    status_code=404,
                    detail="The configured demo workflow is no longer a failed run. Trigger a fresh failing demo workflow.",
                )
        run_id = int(run_data["id"])

        claim = claim_workflow_run(repository, run_data)
        workflow = claim["workflow_run"]

        if claim["accepted"]:
            background_tasks.add_task(
                process_failure,
                repository,
                run_id,
                workflow["id"],
            )

        return JSONResponse(
            status_code=202,
            content={
                "success": True,
                "repository": repository,
                "run_id": run_id,
                "status": "queued" if claim["accepted"] else workflow["status"],
                "message": (
                    "Demo investigation queued."
                    if claim["accepted"]
                    else "Existing demo investigation loaded."
                ),
            },
        )
    except GitHubAPIError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc


@app.get("/api/repositories")
def list_registered_repositories():
    repositories = get_repositories()

    return {
        "total": len(repositories),
        "repositories": repositories,
    }


@app.get("/api/github/{owner}/{repo}/overview")
def get_overview(owner: str, repo: str):
    full_name = f"{owner}/{repo}"

    try:
        repo_info = get_repository_info(full_name)
        commits = get_latest_commits(full_name, limit=5)
        runs = get_workflow_runs(full_name, limit=10)

        return {
            "repository": {
                "full_name": repo_info.get("full_name"),
                "description": repo_info.get("description"),
                "default_branch": repo_info.get("default_branch"),
                "html_url": repo_info.get("html_url"),
                "private": repo_info.get("private"),
            },
            "commits": [
                {
                    "sha": commit.get("sha"),
                    "message": (
                        commit.get("commit", {}).get("message") or ""
                    ).splitlines()[0],
                    "author": (
                        commit.get("commit", {})
                        .get("author", {})
                        .get("name")
                    ),
                }
                for commit in commits
            ],
            "workflow_runs": [
                {
                    "id": run.get("id"),
                    "name": run.get("name"),
                    "status": run.get("status"),
                    "conclusion": run.get("conclusion"),
                    "branch": run.get("head_branch"),
                    "commit_sha": run.get("head_sha"),
                    "url": run.get("html_url"),
                    "created_at": run.get("created_at"),
                }
                for run in runs
            ],
        }

    except GitHubAPIError as exc:
        raise HTTPException(
            status_code=502,
            detail=str(exc),
        ) from exc


@app.get("/api/github/{owner}/{repo}/runs")
def list_runs(owner: str, repo: str):
    full_name = f"{owner}/{repo}"

    try:
        runs = get_workflow_runs(full_name, limit=20)

        return {
            "repository": full_name,
            "total": len(runs),
            "workflow_runs": runs,
        }

    except GitHubAPIError as exc:
        raise HTTPException(
            status_code=502,
            detail=str(exc),
        ) from exc


@app.get("/api/github/{owner}/{repo}/runs/{run_id}/investigation")
def run_investigation(owner: str, repo: str, run_id: int, request: Request):
    try:
        account = _get_session(request)
        access_token = _get_access_token(account)
        result = investigate_workflow_run(
            f"{owner}/{repo}",
            run_id,
            access_token=access_token,
        )
        return JSONResponse(content=result)
    except HTTPException:
        raise
    except GitHubAPIError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc

def _extract_concise_error(failure_text):
    """Extract a useful error line instead of a full traceback."""

    if not failure_text:
        return "CI failure detected."

    preferred_patterns = [
        r"AssertionError:.*",
        r"TypeError:.*",
        r"NameError:.*",
        r"ImportError:.*",
        r"ModuleNotFoundError:.*",
        r"SyntaxError:.*",
        r"ValueError:.*",
        r"KeyError:.*",
        r"FAILED\s+.*",
    ]

    for pattern in preferred_patterns:
        match = re.search(
            pattern,
            failure_text,
            re.IGNORECASE,
        )

        if match:
            return match.group(0).strip()[:1000]

    useful_lines = [
        line.strip()
        for line in failure_text.splitlines()
        if line.strip()
    ]

    return (
        useful_lines[-1][:1000]
        if useful_lines
        else "CI failure detected."
    )


def _generate_deterministic_patch(filename, original_content):
    """
    Generate a narrow fallback patch for a percentage denominator bug.

    The function only produces a diff. It does not modify source files
    or execute the generated code.
    """

    if not isinstance(original_content, str):
        return None

    updated_lines = []
    changed = False

    for line in original_content.splitlines(keepends=True):

        if (
            not changed
            and re.search(
                r"discount|percent|percentage",
                line,
                re.IGNORECASE,
            )
            and re.search(
                r"/\s*\(?\s*10(?:\.0+)?\s*\)?\b",
                line,
            )
        ):
            updated_line = re.sub(
                r"/(\s*)\(?(\s*)10(?:\.0+)?(\s*)\)?\b",
                lambda match: (
                    "/" + match.group(1) + match.group(2)
                    + "100" + match.group(3)
                ),
                line,
                count=1,
            )

            if updated_line != line:
                line = updated_line
                changed = True

        updated_lines.append(line)

    if not changed:
        return None

    diff = difflib.unified_diff(
        original_content.splitlines(keepends=True),
        "".join(updated_lines).splitlines(keepends=True),
        fromfile=f"a/{filename}",
        tofile=f"b/{filename}",
    )

    return "".join(diff)



def _collect_python_context(repo_root, max_files=30, max_file_size=30_000,
                            max_total_size=500_000):
    """Collect bounded Python source/test context, excluding secrets and generated folders."""
    root = Path(repo_root).resolve()
    skipped = {".git", ".venv", "venv", "__pycache__", "node_modules",
               ".pytest_cache", "dist", "build", "site-packages"}
    blocked = {".env", ".env.local", ".env.production",
               "credentials.json", "secrets.json"}
    collected = {}
    total = 0

    for path in root.rglob("*.py"):
        if any(part in skipped for part in path.parts):
            continue
        if path.name in blocked or path.is_symlink() or not path.is_file():
            continue
        try:
            relative = path.relative_to(root).as_posix()
            size = path.stat().st_size
            if size > max_file_size or len(collected) >= max_files:
                continue
            if total + size > max_total_size:
                continue
            content = path.read_text(encoding="utf-8", errors="replace")
            collected[relative] = _redact_secrets(content)
            total += size
        except (OSError, ValueError):
            continue
    return collected


def _redact_secrets(content):
    patterns = [
        (r"(?i)(api[_-]?key|secret|token|password)\s*[:=]\s*['\"][^'\"]+['\"]",
         r"\1=[REDACTED]"),
        (r"\bgh[pousr]_[A-Za-z0-9_]{20,}\b", "[REDACTED_GITHUB_TOKEN]"),
        (r"\bsk-[A-Za-z0-9_-]{20,}\b", "[REDACTED_API_KEY]"),
    ]
    for pattern, replacement in patterns:
        content = re.sub(pattern, replacement, content)
    return content


def _has_pytest_project(repo_root):
    root = Path(repo_root)
    if not root.is_dir():
        return False
    skip = {".git", ".venv", "venv", "__pycache__", "node_modules",
            ".pytest_cache", "dist", "build"}
    for path in root.rglob("*.py"):
        if any(part in skip for part in path.parts):
            continue
        if path.name.startswith("test_") or path.name.endswith("_test.py"):
            return True
    return False


def _summary_text(result):
    summary = (result or {}).get("summary") or {}
    if isinstance(summary, dict):
        return summary.get("raw") or str(summary)
    return str(summary)


def _build_repair_report(repo_full, run_id, root_cause, confidence,
                         patch_summary, verification, attempts):
    lines = [
        "# DevGuardian Investigation Report",
        "",
        f"- Repository: `{repo_full}`",
        f"- GitHub Actions run: `{run_id}`",
        f"- AI confidence: `{confidence:.0%}`",
        f"- Repair attempts: `{attempts}`",
        "",
        "## Root cause",
        root_cause,
        "",
        "## Proposed change",
        patch_summary or "No patch was generated.",
    ]
    if verification and verification.get("status") == "not_run":
        lines += [
            "",
            "## Test verification",
            "- Result: **Not run - Docker unavailable**",
            f"- Original workflow result: {_summary_text(verification.get('baseline'))}",
            "- After patch: Not run; the proposed patch is unverified.",
            f"- Runner detail: {verification.get('verification_error', 'Docker is unavailable in this environment.')}",
        ]
    elif verification:
        lines += [
            "",
            "## Docker verification",
            f"- Result: **{verification.get('status')}**",
            f"- Baseline: {_summary_text(verification.get('baseline'))}",
            f"- After patch: {_summary_text(verification.get('after'))}",
        ]
    return "\n".join(lines)


def process_failure(repo_full: str, run_id: int, workflow_run_db_id: int):
    execution_id = create_agent_execution(
        workflow_run_db_id, current_step="detected"
    )
    current_status = "failed"
    try:
        add_timeline_event(execution_id, "logs", "Fetching workflow logs",
                           status="running")
        result = investigate_workflow_run(repo_full, run_id)
        logs = result.get("logs") or {}
        failure_text = logs.get("log_excerpt", "")
        failure_info = extract_pytest_failures(failure_text)
        failed_tests = failure_info.get("failed_tests") or logs.get("failed_tests") or []
        failure_text = failure_info.get("failures") or failure_info.get("summary") or failure_text
        if not failure_text:
            failure_text = "\n".join(
                item.get("text", "") for item in logs.get("failure_matches", [])
            )
        failure_text = failure_text[-MAX_LOG_EXCERPT:]

        commit = result.get("commit") or {}
        changed_files = [
            item.get("filename") for item in commit.get("files", [])
            if isinstance(item, dict) and item.get("filename")
        ]
        for test_name in (failed_tests or [None]):
            add_failure(
                workflow_run_id=workflow_run_db_id,
                failed_test=test_name,
                error_type=", ".join(failure_info.get("error_types", [])) or None,
                error_message=_extract_concise_error(failure_text),
                raw_logs=failure_text,
                changed_files=changed_files,
            )
        add_timeline_event(execution_id, "logs", "Workflow logs retrieved",
                           status="completed")

        commit_sha = (result.get("run") or {}).get("commit_sha") or commit.get("sha")
        if not commit_sha:
            raise RuntimeError("GitHub run did not provide a commit SHA.")

        add_timeline_event(execution_id, "snapshot", "Downloading failed-commit snapshot",
                           status="running")
        with tempfile.TemporaryDirectory(prefix="devguardian-snapshot-") as temp:
            snapshot_dir = Path(temp) / "repository"
            repo_root = download_repository_snapshot(repo_full, commit_sha, snapshot_dir)
            repo_root = Path(repo_root)
            add_timeline_event(execution_id, "snapshot", "Repository snapshot downloaded",
                               status="completed")

            if not _has_pytest_project(repo_root):
                root_cause = "This repository snapshot does not contain a discoverable pytest test file."
                report = _build_repair_report(repo_full, run_id, root_cause, 0.0,
                                              "Automatic repair was skipped.", None, 0)
                update_agent_execution(execution_id, current_step="review",
                                       status="needs_human_review",
                                       root_cause=root_cause, confidence=0.0,
                                       report_markdown=report)
                save_workflow_run(repo_full, {
                    "id": run_id, "name": (result.get("run") or {}).get("name"),
                    "head_branch": (result.get("run") or {}).get("branch"),
                    "head_sha": commit_sha, "status": "needs_human_review"
                })
                return

            files_context = _collect_python_context(repo_root)
            editable_files = [
                name for name in changed_files
                if name in files_context
                and name.lower().endswith(".py")
                and not Path(name).name.startswith("test_")
                and not Path(name).name.endswith("_test.py")
                and "tests" not in Path(name).parts
            ]
            if not editable_files:
                root_cause = "No changed production Python file was available for a safe automatic patch."
                report = _build_repair_report(repo_full, run_id, root_cause, 0.0,
                                              "Automatic repair was skipped.", None, 0)
                update_agent_execution(execution_id, current_step="review",
                                       status="needs_human_review",
                                       root_cause=root_cause, confidence=0.0,
                                       files_modified_json=[],
                                       report_markdown=report)
                save_workflow_run(repo_full, {
                    "id": run_id, "name": (result.get("run") or {}).get("name"),
                    "head_branch": (result.get("run") or {}).get("branch"),
                    "head_sha": commit_sha, "status": "needs_human_review"
                })
                return

            previous_attempts = []
            verification = None
            repair = None
            max_attempts = 2
            add_timeline_event(execution_id, "analysis", "Analyzing failure with Groq",
                               status="running")

            for attempt in range(1, max_attempts + 1):
                repair = generate_repair(
                    failure_text=failure_text,
                    failed_tests=failed_tests,
                    files=files_context,
                    editable_files=editable_files,
                    previous_attempts=previous_attempts,
                )
                root_cause = repair["root_cause"]
                confidence = float(repair["confidence"])
                file_path = repair.get("file_path")
                patched_content = repair.get("patched_content")
                patch_summary = repair.get("patch_summary", "")

                if not file_path or not patched_content:
                    break

                if file_path not in editable_files:
                    raise RuntimeError("AI selected a file outside the editable allowlist.")

                add_timeline_event(execution_id, f"docker_attempt_{attempt}",
                                   f"Verifying repair attempt {attempt} in Docker",
                                   status="running")
                try:
                    verification = verify_patch(
                        repo_path=repo_root,
                        file_path=file_path,
                        patched_content=patched_content,
                    )
                except DockerRunnerError as exc:
                    original_content = files_context[file_path]
                    patch_diff = "".join(difflib.unified_diff(
                        original_content.splitlines(keepends=True),
                        patched_content.splitlines(keepends=True),
                        fromfile=f"a/{file_path}",
                        tofile=f"b/{file_path}",
                    ))
                    log_text = logs.get("log_excerpt") or ""
                    summary_lines = [
                        line.strip()
                        for line in log_text.splitlines()
                        if re.search(r"\d+\s+(?:passed|failed|errors?|skipped)", line, re.I)
                    ]
                    baseline_summary = (
                        summary_lines[-1]
                        if summary_lines
                        else "GitHub Actions reported a failed test run; exact counts unavailable."
                    )
                    verification = {
                        "status": "not_run",
                        "baseline": {
                            "summary": {"raw": baseline_summary},
                            "logs": log_text[-3000:],
                        },
                        "after": None,
                        "patch_diff": patch_diff,
                        "verification_error": str(exc)[:1500],
                    }
                    break

                if verification.get("status") == "recovered":
                    break

                previous_attempts.append({
                    "attempt": attempt,
                    "file_path": file_path,
                    "patch_summary": patch_summary,
                    "verification_status": verification.get("status"),
                    "test_output": (verification.get("after") or {}).get("logs", "")[-12000:],
                })

            if verification and verification.get("status") == "recovered":
                current_status = "recovered"
            else:
                current_status = "needs_human_review"

            patch_diff = verification.get("patch_diff") if verification else None
            before = verification.get("baseline") if verification else None
            after = verification.get("after") if verification else None
            docker_logs = ""
            if verification:
                docker_logs = (
                    "BASELINE:\n" + (before or {}).get("logs", "")
                    + "\n\nAFTER:\n" + (after or {}).get("logs", "")
                )[-30000:]

            report = _build_repair_report(
                repo_full, run_id,
                repair["root_cause"] if repair else "Groq could not propose a safe patch.",
                float(repair["confidence"]) if repair else 0.0,
                repair.get("patch_summary", "") if repair else "",
                verification, min(max_attempts, len(previous_attempts) + (1 if repair else 0))
            )
            update_agent_execution(
                execution_id,
                current_step="verified" if current_status == "recovered" else "review",
                status=current_status,
                root_cause=repair["root_cause"] if repair else "No safe patch was generated.",
                confidence=float(repair["confidence"]) if repair else 0.0,
                patch_diff=patch_diff,
                files_modified_json=[repair["file_path"]] if repair and repair.get("file_path") else [],
                tests_before_summary=_summary_text(before) if before else None,
                tests_after_summary=(
                    _summary_text(after)
                    if after
                    else "Not run - Docker unavailable; proposed patch is unverified."
                    if verification and verification.get("status") == "not_run"
                    else None
                ),
                docker_logs=docker_logs,
                report_markdown=report,
            )
            add_timeline_event(
                execution_id, "verified",
                "Docker verified the repair" if current_status == "recovered"
                else (
                    "Docker verification unavailable; repair requires human review"
                    if verification and verification.get("status") == "not_run"
                    else "Repair requires human review"
                ),
                status="completed",
                details=report[:1500],
            )
            save_workflow_run(repo_full, {
                "id": run_id,
                "name": (result.get("run") or {}).get("name"),
                "head_branch": (result.get("run") or {}).get("branch"),
                "head_sha": commit_sha,
                "status": current_status,
            })

    except Exception as exc:
        error_report = (
            "# DevGuardian Investigation Error\n\n"
            f"Repository: `{repo_full}`\n\n"
            f"Workflow run: `{run_id}`\n\n"
            f"Error: `{str(exc)[:1500]}`"
        )
        try:
            add_timeline_event(execution_id, "error", "Investigation failed",
                               status="failed", details=str(exc)[:2000])
            update_agent_execution(execution_id, current_step="error",
                                   status="failed", report_markdown=error_report)
            existing = get_workflow_run_record(str(run_id)) or {}
            save_workflow_run(repo_full, {
                "id": run_id,
                "name": existing.get("workflow_name"),
                "head_branch": existing.get("branch"),
                "head_sha": existing.get("commit_sha"),
                "status": "failed",
            })
        except Exception:
            pass


@app.post("/api/github/webhook")
async def github_webhook(
    request: Request,
    background_tasks: BackgroundTasks,
):
    secret = os.getenv("WEBHOOK_SECRET")

    if not secret:
        raise HTTPException(
            status_code=500,
            detail="WEBHOOK_SECRET is not configured.",
        )

    raw_body = await request.body()

    signature = request.headers.get("X-Hub-Signature-256")

    if not signature:
        raise HTTPException(
            status_code=403,
            detail="Missing X-Hub-Signature-256 header.",
        )

    expected_signature = "sha256=" + hmac.new(
        secret.encode("utf-8"),
        raw_body,
        hashlib.sha256,
    ).hexdigest()

    if not hmac.compare_digest(expected_signature, signature):
        raise HTTPException(
            status_code=403,
            detail="Invalid webhook signature.",
        )

    try:
        payload = await request.json()

    except Exception as exc:
        raise HTTPException(
            status_code=400,
            detail="Invalid JSON payload.",
        ) from exc

    if not isinstance(payload, dict):
        raise HTTPException(
            status_code=400,
            detail="Webhook payload must be a JSON object.",
        )

    if payload.get("action") != "completed":
        return {
            "status": "ignored",
            "reason": "Not a completed workflow run.",
        }

    run_data = payload.get("workflow_run") or {}

    if run_data.get("conclusion") != "failure":
        return {
            "status": "ignored",
            "reason": "Workflow run did not fail.",
        }

    repository_data = payload.get("repository") or {}
    nested_repository = run_data.get("repository") or {}

    full_name = (
        repository_data.get("full_name")
        or nested_repository.get("full_name")
    )

    run_id = run_data.get("id")

    if not full_name or not run_id:
        raise HTTPException(
            status_code=400,
            detail="Missing repository name or workflow run ID.",
        )

    # Atomically claim this run to prevent concurrent duplicate processing.
    claim = claim_workflow_run(full_name, run_data)

    if not claim["accepted"]:
        return {
            "status": "already_processed",
            "workflow_run_id": claim["workflow_run"]["id"],
        }

    workflow_run_db_id = claim["workflow_run"]["id"]

    background_tasks.add_task(
        process_failure,
        full_name,
        int(run_id),
        workflow_run_db_id,
    )

    return JSONResponse(
        status_code=202,
        content={
            "status": "processing",
            "workflow_run_id": workflow_run_db_id,
        },
    )



@app.get("/api/github/{owner}/{repo}/runs/{run_id}/result")
def saved_run_result(owner: str, repo: str, run_id: int):
    """Return the latest persisted AI investigation result."""
    full_name = f"{owner}/{repo}"
    result = get_saved_run_result(full_name, str(run_id))

    if not result:
        raise HTTPException(status_code=404, detail="Investigation not found.")

    return result


@app.get("/api/github/{owner}/{repo}/runs/{run_id}/timeline")
def saved_run_timeline(owner: str, repo: str, run_id: int):
    """Return the investigation timeline."""
    full_name = f"{owner}/{repo}"
    result = get_saved_run_result(full_name, str(run_id))

    if not result:
        raise HTTPException(status_code=404, detail="Investigation not found.")

    return {
        "repository": full_name,
        "workflow_run_id": run_id,
        "timeline": result["timeline"],
    }


@app.get("/api/github/{owner}/{repo}/runs/{run_id}/report")
def saved_run_report(owner: str, repo: str, run_id: int):
    """Return the saved Markdown investigation report."""
    full_name = f"{owner}/{repo}"
    result = get_saved_run_result(full_name, str(run_id))

    if not result:
        raise HTTPException(status_code=404, detail="Investigation not found.")

    if not result.get("report_markdown"):
        raise HTTPException(status_code=404, detail="Investigation report not available.")

    return {
        "repository": full_name,
        "workflow_run_id": run_id,
        "report_markdown": result["report_markdown"],
    }


def _build_project_analysis_report(
    project_name,
    root_cause,
    confidence,
    patch_summary,
    baseline,
    verification,
    attempts,
):
    """Build a Markdown report for an uploaded-project investigation."""

    lines = [
        "# DevGuardian Project Investigation",
        "",
        f"- Project: `{project_name}`",
        (f"- AI confidence estimate (not test verification): `{confidence:.0%}`" if confidence and confidence > 0 else "- AI confidence estimate: Not provided by the model"),
        f"- Repair attempts: `{attempts}`",
        "",
        "## Root cause",
        root_cause,
        "",
        "## Proposed change",
        patch_summary or "No automatic patch was generated.",
        "",
        "## Original test results",
        _summary_text(baseline),
    ]

    if verification and verification.get("status") == "not_run":
        lines += [
            "",
            "## Test verification",
            "- Result: **Not run - Docker unavailable**",
            f"- Original tests: {_summary_text(verification.get('baseline'))}",
            "- Tests after patch: Not run - the proposed patch has not been executed.",
            f"- Runner detail: {verification.get('verification_error', 'Docker is unavailable in this hosted environment.')}",
        ]
    elif verification:
        lines += [
            "",
            "## Docker verification",
            f"- Result: **{verification.get('status')}**",
            f"- Before patch: {_summary_text(verification.get('baseline'))}",
            f"- After patch: {_summary_text(verification.get('after'))}",
        ]

    return "\n".join(lines)


def process_uploaded_project(
    project_id,
    analysis_id,
    project_path,
    project_name,
):
    """Investigate an uploaded project without modifying its original files."""

    baseline = None
    verification = None
    source_only = False
    repair = None
    previous_attempts = []

    try:
        update_project_analysis(
            analysis_id,
            current_step="baseline",
            status="running",
        )

        add_project_analysis_event(
            analysis_id,
            "baseline",
            "Running original tests in isolated Docker",
            status="running",
        )

        try:
            baseline = run_baseline_tests(project_path)
        except DockerRunnerError as exc:
            source_only = True
            baseline = {
                "returncode": -1,
                "logs": f"Docker verification was not run: {exc}",
                "summary": {
                    "raw": "Not run - Docker unavailable",
                    "failed": [],
                    "errors": [],
                },
                "timed_out": False,
            }

            add_project_analysis_event(
                analysis_id,
                "baseline",
                "Docker unavailable; continuing with source-only AI analysis",
                status="completed",
                details=str(exc)[:3000],
            )

        if not source_only and not _has_pytest_project(project_path):
            raise RuntimeError(
                "No pytest test files were found in the uploaded project."
            )

        add_project_analysis_event(
            analysis_id,
            "baseline",
            "Original tests skipped - Docker unavailable" if source_only else "Original test execution completed",
            status="skipped" if source_only else "completed" if baseline["returncode"] == 0 else "failed",
            details=baseline.get("logs", "")[-3000:],
        )

        baseline_summary = _summary_text(baseline)

        # A passing baseline is not a repair.
        if not source_only and baseline["returncode"] == 0:
            root_cause = (
                "The original project tests are already passing. "
                "No failing test was found for DevGuardian to repair."
            )

            report = _build_project_analysis_report(
                project_name,
                root_cause,
                1.0,
                "No repair was necessary.",
                baseline,
                None,
                0,
            )

            update_project_analysis(
                analysis_id,
                current_step="completed",
                status="baseline_already_passing",
                root_cause=root_cause,
                confidence=1.0,
                tests_before_summary=baseline_summary,
                tests_after_summary=baseline_summary,
                report_markdown=report,
            )

            add_project_analysis_event(
                analysis_id,
                "completed",
                "Original tests passed; no repair was needed",
                status="completed",
            )
            return

        # A timeout or infrastructure error is not automatically a code bug.
        if not source_only and baseline.get("timed_out"):
            raise RuntimeError(
                "The original test execution timed out. "
                "Automatic repair was skipped."
            )

        failure_info = extract_pytest_failures(
            baseline.get("logs", "")
        ) or {}

        failed_tests = failure_info.get("failed_tests") or []

        failure_text = (
            failure_info.get("failures")
            or failure_info.get("summary")
            or baseline.get("logs", "")
        )

        if not isinstance(failure_text, str):
            failure_text = str(failure_text)

        if source_only:
            failed_tests = []
            failure_text = (
                "Docker is unavailable in this hosted environment. "
                "Tests were NOT run. Analyse the uploaded Python source "
                "files for clear, evidence-based defects and propose a "
                "minimal patch only if justified. Do not claim tests passed "
                "or that the patch was verified. If uncertain, return no patch."
            )

        # Do not send arbitrary Docker/build errors to the repair model.
        summary = baseline.get("summary") or {}

        if not source_only and (
            not summary.get("failed")
            and not summary.get("errors")
        ):
            raise RuntimeError(
                "Tests did not complete successfully, but no pytest "
                "failure or error was identified. Automatic repair "
                "was skipped for human review."
            )

        failure_text = failure_text[-MAX_LOG_EXCERPT:]

        update_project_analysis(
            analysis_id,
            current_step="context",
            status="running",
            tests_before_summary=baseline_summary,
        )

        add_project_analysis_event(
            analysis_id,
            "context",
            "Collecting Python source and test files",
            status="running",
        )

        files_context = _collect_python_context(project_path)

        editable_files = [
            name
            for name in files_context
            if name.lower().endswith(".py")
            and not Path(name).name.startswith("test_")
            and not Path(name).name.endswith("_test.py")
            and Path(name).name.lower() != "conftest.py"
            and "tests" not in {
                part.lower() for part in Path(name).parts
            }
        ]

        if not editable_files:
            raise RuntimeError(
                "No editable production Python source files were found."
            )

        add_project_analysis_event(
            analysis_id,
            "context",
            "Python investigation context collected",
            status="completed",
            details=(
                f"{len(files_context)} files collected; "
                f"{len(editable_files)} editable source files."
            ),
        )

        update_project_analysis(
            analysis_id,
            current_step="analysis",
            status="running",
        )

        add_project_analysis_event(
            analysis_id,
            "analysis",
            "Investigating failure with Groq",
            status="running",
        )

        max_attempts = 2

        for attempt in range(1, max_attempts + 1):

            repair = generate_repair(
                failure_text=failure_text,
                failed_tests=failed_tests,
                files=files_context,
                editable_files=editable_files,
                previous_attempts=previous_attempts,
                analysis_mode="source_only" if source_only else "ci_failure",
            )

            file_path = repair.get("file_path")
            patched_content = repair.get("patched_content")

            if attempt == 1:
                add_project_analysis_event(
                    analysis_id,
                    "analysis",
                    "Groq analysis completed",
                    status="completed",
                    details="Root-cause analysis and patch proposal have been generated.",
                )

            if not file_path or not patched_content:
                break

            if file_path not in editable_files:
                raise RuntimeError(
                    "AI selected a file outside the editable allowlist."
                )

            if source_only:
                source_file = Path(project_path) / file_path
                original_content = source_file.read_text(encoding="utf-8")
                patch_diff = "".join(difflib.unified_diff(
                    original_content.splitlines(keepends=True),
                    patched_content.splitlines(keepends=True),
                    fromfile=f"a/{file_path}",
                    tofile=f"b/{file_path}",
                ))

                verification = {
                    "status": "not_run",
                    "baseline": baseline,
                    "after": None,
                    "patch_diff": patch_diff,
                    "verification_error": baseline.get("logs", "")[-1500:],
                }

                add_project_analysis_event(
                    analysis_id,
                    "verification",
                    "Test verification skipped - Docker unavailable",
                    status="skipped",
                    details="The proposed patch was generated but was not executed. No test-pass claim is made.",
                )
                add_project_analysis_event(
                    analysis_id,
                    "review",
                    "Proposed patch ready for human review",
                    status="completed",
                    details="Review the diff before applying it. The uploaded original remains unchanged.",
                )
                break

            update_project_analysis(
                analysis_id,
                current_step=f"docker_attempt_{attempt}",
                status="running",
            )

            add_project_analysis_event(
                analysis_id,
                f"docker_attempt_{attempt}",
                f"Verifying proposed repair attempt {attempt}",
                status="running",
            )

            verification = verify_patch(
                repo_path=project_path,
                file_path=file_path,
                patched_content=patched_content,
            )

            if verification.get("status") == "recovered":
                break

            previous_attempts.append({
                "attempt": attempt,
                "file_path": file_path,
                "patch_summary": repair.get("patch_summary", ""),
                "verification_status": verification.get("status"),
                "test_output": (
                    verification.get("after") or {}
                ).get("logs", "")[-12000:],
            })

            add_project_analysis_event(
                analysis_id,
                f"docker_attempt_{attempt}",
                f"Repair attempt {attempt} did not recover all tests",
                status="failed",
                details=(
                    (verification.get("after") or {}).get("logs", "")
                )[-3000:],
            )

        recovered = bool(
            verification
            and verification.get("status") == "recovered"
        )

        final_status = (
            "recovered" if recovered else "needs_human_review"
        )

        root_cause = (
            repair.get("root_cause")
            if repair
            else "The AI could not propose a safe automatic repair."
        )

        confidence = (
            float(repair.get("confidence", 0))
            if repair
            else 0.0
        )

        patch_summary = (
            repair.get("patch_summary", "")
            if repair
            else "Automatic repair was not generated."
        )

        patch_diff = (
            verification.get("patch_diff")
            if verification
            else None
        )

        before = (
            verification.get("baseline")
            if verification
            else baseline
        )

        after = (
            verification.get("after")
            if verification
            else None
        )

        docker_logs = (
            "ORIGINAL BASELINE:\n"
            + baseline.get("logs", "")
            + "\n\nPATCH VERIFICATION:\n"
            + (
                (
                    (before or {}).get("logs", "")
                    + "\n"
                    + (after or {}).get("logs", "")
                )
                if verification
                else "No patch verification was completed."
            )
        )[-30000:]

        report = _build_project_analysis_report(
            project_name,
            root_cause,
            confidence,
            patch_summary,
            baseline,
            verification,
            len(previous_attempts) + (1 if repair else 0),
        )

        update_project_analysis(
            analysis_id,
            current_step="completed" if recovered else "review",
            status=final_status,
            root_cause=root_cause,
            confidence=confidence,
            patch_diff=patch_diff,
            files_modified_json=(
                [repair["file_path"]]
                if repair and repair.get("file_path")
                else []
            ),
            tests_before_summary=_summary_text(before) if before else baseline_summary,
            tests_after_summary=(
                _summary_text(after)
                if after
                else "Not run - Docker unavailable; proposed patch is unverified."
                if verification and verification.get("status") == "not_run"
                else None
            ),
            docker_logs=docker_logs,
            report_markdown=report,
        )

        add_project_analysis_event(
            analysis_id,
            "completed" if recovered else "review",
            "Docker verified the proposed repair"
            if recovered
            else "Investigation saved; human review required",
            status="completed",
            details=report[:1500],
        )
        add_project_analysis_event(
            analysis_id,
            "completed",
            "Investigation report saved",
            status="completed",
        )

    except Exception as exc:
        error_message = str(exc)[:2000]

        report = (
            "# DevGuardian Project Investigation Error\n\n"
            f"- Project: `{project_name}`\n"
            f"- Error: `{error_message}`\n"
        )

        try:
            update_project_analysis(
                analysis_id,
                current_step="error",
                status="failed",
                root_cause=error_message,
                report_markdown=report,
            )

            add_project_analysis_event(
                analysis_id,
                "error",
                "Project investigation failed",
                status="failed",
                details=error_message,
            )
        except Exception:
            pass


@app.post("/api/projects/{project_id}/analyze", status_code=202)
def analyze_uploaded_project(project_id: str, background_tasks: BackgroundTasks, request: Request):
    """Start a background investigation for an uploaded ZIP project."""

    project = get_uploaded_project(project_id)

    if not project:
        raise HTTPException(
            status_code=404,
            detail="Uploaded project was not found.",
        )

    

    # Protect GitHub-imported projects from access by other accounts.
    if project.get("owner_account_id") is not None:
        account = _get_session(request)

        if account.get("github_account_id") != project["owner_account_id"]:
            raise HTTPException(
                status_code=404,
                detail="Uploaded project was not found.",
            )

    if not project.get("readiness", {}).get("ready_for_local_analysis"):
        raise HTTPException(
            status_code=422,
            detail="This project is not ready for local analysis.",
        )

    stored_path = Path(project["storage_path"])

    if stored_path.is_symlink():
        raise HTTPException(
            status_code=400,
            detail="Invalid project storage path.",
        )

    uploads_root = (
        Path(__file__).resolve().parent / "uploads"
    ).resolve()

    project_path = stored_path.resolve()

    if (
        not project_path.is_relative_to(uploads_root)
        or not project_path.is_dir()
    ):
        raise HTTPException(
            status_code=400,
            detail="Project storage path is invalid or unavailable.",
        )

    try:
        analysis_id = create_project_analysis(project_id)
    except ValueError as exc:
        raise HTTPException(
            status_code=409,
            detail=str(exc),
        ) from exc

    add_project_analysis_event(
        analysis_id,
        "queued",
        "Project analysis queued",
        status="completed",
    )

    background_tasks.add_task(
        process_uploaded_project,
        project_id,
        analysis_id,
        str(project_path),
        project.get("project_name") or project_id,
    )

    return {
        "success": True,
        "analysis_id": analysis_id,
        "project_id": project_id,
        "status": "queued",
        "message": "Project investigation has been queued.",
    }


@app.get("/api/projects/{project_id}/analysis")
def get_uploaded_project_analysis(project_id: str, request: Request):
    """Get the latest project investigation, progress and report."""

    project = get_uploaded_project(project_id)

    if not project:
        raise HTTPException(
            status_code=404,
            detail="Uploaded project was not found.",
        )

    

    # Protect GitHub-imported projects from access by other accounts.
    if project.get("owner_account_id") is not None:
        account = _get_session(request)

        if account.get("github_account_id") != project["owner_account_id"]:
            raise HTTPException(
                status_code=404,
                detail="Uploaded project was not found.",
            )

    analysis = get_project_analysis(project_id)

    return {
        "project_id": project_id,
        "project_name": project.get("project_name"),
        "project_status": project.get("status"),
        "analysis": analysis,
    }
