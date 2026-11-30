import json
import sqlite3
from pathlib import Path
from datetime import datetime


BASE_DIR = Path(__file__).resolve().parent
DATABASE_PATH = BASE_DIR / "devguardian.db"


def get_connection():
    """Create a configured SQLite connection."""
    connection = sqlite3.connect(
        DATABASE_PATH,
        timeout=30,
    )
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    connection.execute("PRAGMA busy_timeout = 30000")
    return connection


def _ensure_column(connection, table, column, definition):
    """Add a column when upgrading an existing database."""
    columns = {
        row["name"]
        for row in connection.execute(
            f"PRAGMA table_info({table})"
        ).fetchall()
    }

    if column not in columns:
        connection.execute(
            f"ALTER TABLE {table} ADD COLUMN {column} {definition}"
        )


def initialize_database():
    """Create tables and safely upgrade existing database columns."""

    connection = get_connection()

    try:
        connection.execute("PRAGMA journal_mode = WAL")

        connection.executescript("""
            CREATE TABLE IF NOT EXISTS repositories (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                full_name TEXT UNIQUE NOT NULL,
                url TEXT NOT NULL,
                is_monitored INTEGER DEFAULT 1,
                created_at DATETIME DEFAULT CURRENT_TIMESTAMP
            );

            CREATE TABLE IF NOT EXISTS workflow_runs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                repo_full_name TEXT NOT NULL,
                github_run_id TEXT UNIQUE NOT NULL,
                workflow_name TEXT,
                branch TEXT,
                commit_sha TEXT,
                status TEXT NOT NULL,
                created_at DATETIME DEFAULT CURRENT_TIMESTAMP
            );

            CREATE TABLE IF NOT EXISTS failures (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                workflow_run_id INTEGER NOT NULL,
                failed_test TEXT,
                error_type TEXT,
                error_message TEXT,
                raw_logs TEXT,
                changed_files_json TEXT,
                FOREIGN KEY (workflow_run_id)
                    REFERENCES workflow_runs(id)
            );

            CREATE TABLE IF NOT EXISTS agent_executions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                workflow_run_id INTEGER NOT NULL,
                current_step TEXT,
                root_cause TEXT,
                confidence REAL,
                patch_diff TEXT,
                files_modified_json TEXT,
                tests_before_summary TEXT,
                tests_after_summary TEXT,
                docker_logs TEXT,
                report_markdown TEXT,
                draft_pr_url TEXT,
                status TEXT DEFAULT 'running',
                started_at DATETIME DEFAULT CURRENT_TIMESTAMP,
                completed_at DATETIME,
                FOREIGN KEY (workflow_run_id)
                    REFERENCES workflow_runs(id)
            );

            CREATE TABLE IF NOT EXISTS timeline_events (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                execution_id INTEGER NOT NULL,
                step_key TEXT NOT NULL,
                label TEXT NOT NULL,
                status TEXT NOT NULL,
                timestamp DATETIME DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY (execution_id)
                    REFERENCES agent_executions(id)
            );
        """)


        connection.executescript("""
              CREATE TABLE IF NOT EXISTS oauth_states (
                  state_hash TEXT PRIMARY KEY,
                  created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
                  expires_at DATETIME NOT NULL
              );

              CREATE TABLE IF NOT EXISTS github_accounts (
                  id INTEGER PRIMARY KEY AUTOINCREMENT,
                  github_user_id TEXT UNIQUE NOT NULL,
                  login TEXT NOT NULL,
                  display_name TEXT,
                  avatar_url TEXT,
                  encrypted_access_token TEXT NOT NULL,
                  token_scope TEXT,
                  created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
                  updated_at DATETIME DEFAULT CURRENT_TIMESTAMP
              );

              CREATE TABLE IF NOT EXISTS auth_sessions (
                  session_token_hash TEXT PRIMARY KEY,
                  github_account_id INTEGER NOT NULL,
                  created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
                  expires_at DATETIME NOT NULL,
                  FOREIGN KEY (github_account_id)
                      REFERENCES github_accounts(id) ON DELETE CASCADE
              );

              CREATE TABLE IF NOT EXISTS uploaded_projects (
                  id INTEGER PRIMARY KEY AUTOINCREMENT,
                  project_id TEXT UNIQUE NOT NULL,
                  original_filename TEXT NOT NULL,
                  project_name TEXT,
                  storage_path TEXT NOT NULL,
                  file_size INTEGER NOT NULL,
                  sha256 TEXT NOT NULL,
                  readiness_json TEXT NOT NULL,
                  status TEXT DEFAULT 'uploaded',
                  owner_account_id INTEGER,
                  created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
                  FOREIGN KEY (owner_account_id)
                      REFERENCES github_accounts(id) ON DELETE SET NULL
              );
        """)

        # Safe migrations for databases created by earlier versions.
        _ensure_column(
            connection, "timeline_events", "details", "TEXT"
        )
        _ensure_column(
            connection, "workflow_runs", "updated_at", "DATETIME"
        )

        connection.commit()
        print("DevGuardian database initialized successfully!")

    except Exception:
        connection.rollback()
        raise

    finally:
        connection.close()


def add_repository(full_name, url):
    """Register a repository, or return its existing record."""

    connection = get_connection()

    try:
        connection.execute(
            """
            INSERT OR IGNORE INTO repositories (full_name, url)
            VALUES (?, ?)
            """,
            (full_name, url),
        )

        connection.commit()

        row = connection.execute(
            """
            SELECT *
            FROM repositories
            WHERE full_name = ?
            """,
            (full_name,),
        ).fetchone()

        return dict(row)

    finally:
        connection.close()


def get_repositories():
    """Retrieve registered repositories."""

    connection = get_connection()

    try:
        rows = connection.execute("""
            SELECT *
            FROM repositories
            ORDER BY created_at DESC
        """).fetchall()

        return [dict(row) for row in rows]

    finally:
        connection.close()


def save_workflow_run(repo_full_name, run_data):
    """Insert or update a GitHub Actions workflow run."""

    github_run_id = run_data.get("id")

    if github_run_id is None:
        raise ValueError("Workflow run data is missing its GitHub run ID.")

    github_run_id = str(github_run_id)

    workflow_name = run_data.get("name")
    branch = run_data.get("head_branch")
    commit_sha = run_data.get("head_sha")
    status = (
        run_data.get("status")
        or run_data.get("conclusion")
        or "unknown"
    )

    connection = get_connection()

    try:
        connection.execute(
            """
            INSERT INTO workflow_runs (
                repo_full_name,
                github_run_id,
                workflow_name,
                branch,
                commit_sha,
                status,
                updated_at
            )
            VALUES (?, ?, ?, ?, ?, ?, CURRENT_TIMESTAMP)

            ON CONFLICT(github_run_id)
            DO UPDATE SET
                repo_full_name = excluded.repo_full_name,
                workflow_name = excluded.workflow_name,
                branch = excluded.branch,
                commit_sha = excluded.commit_sha,
                status = excluded.status,
                updated_at = CURRENT_TIMESTAMP
            """,
            (
                repo_full_name,
                github_run_id,
                workflow_name,
                branch,
                commit_sha,
                status,
            ),
        )

        connection.commit()

        row = connection.execute(
            """
            SELECT *
            FROM workflow_runs
            WHERE github_run_id = ?
            """,
            (github_run_id,),
        ).fetchone()

        return dict(row)

    finally:
        connection.close()


def get_workflow_run_record(github_run_id):
    """Find a saved workflow run by its GitHub run ID."""

    connection = get_connection()

    try:
        row = connection.execute(
            """
            SELECT *
            FROM workflow_runs
            WHERE github_run_id = ?
            """,
            (str(github_run_id),),
        ).fetchone()

        return dict(row) if row else None

    finally:
        connection.close()


def create_agent_execution(workflow_run_db_id, current_step="detected"):
    """Create an investigation execution."""

    connection = get_connection()

    try:
        cursor = connection.execute(
            """
            INSERT INTO agent_executions (
                workflow_run_id,
                current_step,
                status
            )
            VALUES (?, ?, 'running')
            """,
            (workflow_run_db_id, current_step),
        )

        connection.commit()
        return cursor.lastrowid

    finally:
        connection.close()


def add_failure(
    workflow_run_id,
    failed_test=None,
    error_type=None,
    error_message=None,
    raw_logs=None,
    changed_files=None,
):
    """Save extracted CI failure information."""

    if isinstance(error_type, (list, dict)):
        error_type = json.dumps(error_type)

    if isinstance(changed_files, (list, dict)):
        changed_files_json = json.dumps(changed_files)
    else:
        changed_files_json = json.dumps(changed_files or [])

    connection = get_connection()

    try:
        cursor = connection.execute(
            """
            INSERT INTO failures (
                workflow_run_id,
                failed_test,
                error_type,
                error_message,
                raw_logs,
                changed_files_json
            )
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (
                workflow_run_id,
                failed_test,
                error_type,
                error_message,
                raw_logs,
                changed_files_json,
            ),
        )

        connection.commit()
        return cursor.lastrowid

    finally:
        connection.close()


def add_timeline_event(
    execution_id,
    step_key,
    label,
    status="completed",
    details=None,
):
    """Add an event to the investigation timeline."""

    connection = get_connection()

    try:
        cursor = connection.execute(
            """
            INSERT INTO timeline_events (
                execution_id,
                step_key,
                label,
                status,
                details
            )
            VALUES (?, ?, ?, ?, ?)
            """,
            (
                execution_id,
                step_key,
                label,
                status,
                details,
            ),
        )

        connection.commit()
        return cursor.lastrowid

    finally:
        connection.close()


def update_agent_execution(
    execution_id,
    current_step=None,
    status=None,
    **fields,
):
    """Update an investigation execution."""

    allowed_fields = {
        "root_cause",
        "confidence",
        "patch_diff",
        "files_modified_json",
        "tests_before_summary",
        "tests_after_summary",
        "docker_logs",
        "report_markdown",
        "draft_pr_url",
    }

    updates = {}

    if current_step is not None:
        updates["current_step"] = current_step

    if status is not None:
        updates["status"] = status

    for key, value in fields.items():
        if key not in allowed_fields:
            raise ValueError(f"Unsupported execution field: {key}")

        if key in {"files_modified_json"} and isinstance(value, (list, dict)):
            value = json.dumps(value)

        updates[key] = value

    if status in {
    "completed",
    "failed",
    "recovered",
    "needs_human_review",
}:
        updates["completed_at"] = datetime.now().isoformat()

    if not updates:
        return

    assignments = ", ".join(
        f"{column} = ?" for column in updates
    )

    values = list(updates.values())
    values.append(execution_id)

    connection = get_connection()

    try:
        connection.execute(
            f"""
            UPDATE agent_executions
            SET {assignments}
            WHERE id = ?
            """,
            values,
        )

        connection.commit()

    finally:
        connection.close()


if __name__ == "__main__":
    initialize_database()


def claim_workflow_run(repo_full_name, run_data):
    """Atomically claim a workflow run for investigation.

    Failed runs may be retried. Active and completed runs are protected.
    """
    github_run_id = str(run_data.get("id") or "")
    if not github_run_id:
        raise ValueError("Missing GitHub workflow run ID.")

    protected_statuses = {
        "investigating",
        "completed",
        "recovered",
        "needs_human_review",
    }

    connection = get_connection()
    try:
        connection.execute("BEGIN IMMEDIATE")

        existing = connection.execute(
            "SELECT * FROM workflow_runs WHERE github_run_id = ?",
            (github_run_id,),
        ).fetchone()

        if existing and existing["status"] in protected_statuses:
            latest_execution = connection.execute(
                """
                SELECT id, status FROM agent_executions
                WHERE workflow_run_id = ?
                ORDER BY id DESC LIMIT 1
                """,
                (existing["id"],),
            ).fetchone()

            # A previous request may have inserted the workflow row but the
            # background task never started (for example, after a host restart).
            # Re-queue only when there is no execution record; otherwise preserve
            # the existing investigation and avoid duplicate concurrent work.
            if latest_execution is not None:
                connection.rollback()
                return {
                    "accepted": False,
                    "workflow_run": dict(existing),
                }

            connection.execute(
                """
                UPDATE workflow_runs
                SET status = 'investigating',
                    updated_at = CURRENT_TIMESTAMP
                WHERE github_run_id = ?
                """,
                (github_run_id,),
            )

        name = run_data.get("name")
        branch = run_data.get("head_branch")
        sha = run_data.get("head_sha")

        if existing:
            connection.execute(
                """
                UPDATE workflow_runs
                SET repo_full_name = ?,
                    workflow_name = COALESCE(?, workflow_name),
                    branch = COALESCE(?, branch),
                    commit_sha = COALESCE(?, commit_sha),
                    status = 'investigating',
                    updated_at = CURRENT_TIMESTAMP
                WHERE github_run_id = ?
                """,
                (repo_full_name, name, branch, sha, github_run_id),
            )
        else:
            connection.execute(
                """
                INSERT INTO workflow_runs (
                    repo_full_name, github_run_id,
                    workflow_name, branch, commit_sha,
                    status, updated_at
                )
                VALUES (?, ?, ?, ?, ?, 'investigating', CURRENT_TIMESTAMP)
                """,
                (repo_full_name, github_run_id, name, branch, sha),
            )

        row = connection.execute(
            "SELECT * FROM workflow_runs WHERE github_run_id = ?",
            (github_run_id,),
        ).fetchone()

        connection.commit()
        return {
            "accepted": True,
            "workflow_run": dict(row),
        }
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()


def get_saved_run_result(repo_full_name, github_run_id):
    """Retrieve the latest saved investigation, failures and timeline."""
    connection = get_connection()
    try:
        workflow = connection.execute(
            """
            SELECT * FROM workflow_runs
            WHERE repo_full_name = ? AND github_run_id = ?
            """,
            (repo_full_name, str(github_run_id)),
        ).fetchone()

        if not workflow:
            return None

        workflow = dict(workflow)

        execution_row = connection.execute(
            """
            SELECT * FROM agent_executions
            WHERE workflow_run_id = ?
            ORDER BY id DESC LIMIT 1
            """,
            (workflow["id"],),
        ).fetchone()

        execution = dict(execution_row) if execution_row else None
        timeline = []
        failures = []

        if execution:
            try:
                execution["files_modified"] = json.loads(
                    execution.get("files_modified_json") or "[]"
                )
            except (ValueError, TypeError):
                execution["files_modified"] = []

            timeline = [
                dict(row) for row in connection.execute(
                    """
                    SELECT id, step_key, label, status, timestamp, details
                    FROM timeline_events
                    WHERE execution_id = ?
                    ORDER BY id ASC
                    """,
                    (execution["id"],),
                ).fetchall()
            ]

        failures = [
            dict(row) for row in connection.execute(
                """
                SELECT id, failed_test, error_type, error_message,
                       raw_logs, changed_files_json
                FROM failures
                WHERE workflow_run_id = ?
                ORDER BY id ASC
                """,
                (workflow["id"],),
            ).fetchall()
        ]

        for failure in failures:
            try:
                failure["changed_files"] = json.loads(
                    failure.pop("changed_files_json") or "[]"
                )
            except (ValueError, TypeError):
                failure["changed_files"] = []

        return {
            "repository": repo_full_name,
            "workflow_run": workflow,
            "execution": execution,
            "failures": failures,
            "timeline": timeline,
            "report_markdown": (
                execution.get("report_markdown") if execution else None
            ),
        }
    finally:
        connection.close()


def initialize_project_analysis_tables():
    """Create storage for investigations originating from uploaded ZIP projects."""
    connection = get_connection()
    try:
        connection.executescript("""
            CREATE TABLE IF NOT EXISTS project_analyses (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                project_id TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'queued',
                current_step TEXT DEFAULT 'queued',
                root_cause TEXT,
                confidence REAL DEFAULT 0,
                patch_diff TEXT,
                files_modified_json TEXT,
                tests_before_summary TEXT,
                tests_after_summary TEXT,
                docker_logs TEXT,
                report_markdown TEXT,
                created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
                updated_at DATETIME DEFAULT CURRENT_TIMESTAMP,
                completed_at DATETIME,
                FOREIGN KEY (project_id)
                    REFERENCES uploaded_projects(project_id)
                    ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS project_analysis_events (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                analysis_id INTEGER NOT NULL,
                step_key TEXT NOT NULL,
                label TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'completed',
                details TEXT,
                created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY (analysis_id)
                    REFERENCES project_analyses(id)
                    ON DELETE CASCADE
            );

            CREATE INDEX IF NOT EXISTS idx_project_analyses_project
                ON project_analyses(project_id, id);

            CREATE INDEX IF NOT EXISTS idx_project_events_analysis
                ON project_analysis_events(analysis_id, id);
        """)
        connection.commit()
    finally:
        connection.close()


def get_uploaded_project(project_id):
    """Retrieve an uploaded project by its public project ID."""
    connection = get_connection()
    try:
        row = connection.execute(
            """
            SELECT project_id, original_filename, project_name,
                   storage_path, file_size, sha256, readiness_json,
                   status, created_at, owner_account_id
            FROM uploaded_projects
            WHERE project_id = ?
            """,
            (project_id,),
        ).fetchone()

        if not row:
            return None

        result = dict(row)

        try:
            import json
            result["readiness"] = json.loads(
                result.pop("readiness_json")
            )
        except (ValueError, TypeError):
            result["readiness"] = {}

        return result
    finally:
        connection.close()


def create_project_analysis(project_id, current_step="queued"):
    """Create an analysis record, preventing simultaneous active analyses."""
    connection = get_connection()
    try:
        connection.execute("BEGIN IMMEDIATE")

        project = connection.execute(
            "SELECT project_id FROM uploaded_projects WHERE project_id = ?",
            (project_id,),
        ).fetchone()

        if not project:
            raise ValueError("Uploaded project was not found.")

        active = connection.execute(
            """
            SELECT id FROM project_analyses
            WHERE project_id = ?
              AND status IN ('queued', 'running')
            ORDER BY id DESC LIMIT 1
            """,
            (project_id,),
        ).fetchone()

        if active:
            raise ValueError("An analysis is already running for this project.")

        cursor = connection.execute(
            """
            INSERT INTO project_analyses (
                project_id, status, current_step
            )
            VALUES (?, 'queued', ?)
            """,
            (project_id, current_step),
        )

        connection.execute(
            """
            UPDATE uploaded_projects
            SET status = 'analyzing'
            WHERE project_id = ?
            """,
            (project_id,),
        )

        connection.commit()
        return cursor.lastrowid
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()


def add_project_analysis_event(
    analysis_id, step_key, label,
    status="completed", details=None
):
    """Append one event to an uploaded-project analysis timeline."""
    connection = get_connection()
    try:
        cursor = connection.execute(
            """
            INSERT INTO project_analysis_events (
                analysis_id, step_key, label, status, details
            )
            VALUES (?, ?, ?, ?, ?)
            """,
            (analysis_id, step_key, label, status, details),
        )
        connection.commit()
        return cursor.lastrowid
    finally:
        connection.close()


def update_project_analysis(
    analysis_id, current_step=None, status=None, **fields
):
    """Update an uploaded-project investigation."""
    allowed_fields = {
        "root_cause",
        "confidence",
        "patch_diff",
        "files_modified_json",
        "tests_before_summary",
        "tests_after_summary",
        "docker_logs",
        "report_markdown",
    }

    updates = {}

    if current_step is not None:
        updates["current_step"] = current_step

    if status is not None:
        updates["status"] = status

    for key, value in fields.items():
        if key not in allowed_fields:
            raise ValueError(f"Unsupported project-analysis field: {key}")

        if key == "files_modified_json" and isinstance(value, (list, dict)):
            import json
            value = json.dumps(value)

        updates[key] = value

    if status in {"recovered", "needs_human_review", "failed", "baseline_already_passing"}:
        updates["completed_at"] = "CURRENT_TIMESTAMP"

    if not updates:
        return

    connection = get_connection()
    try:
        assignments = []
        values = []

        for key, value in updates.items():
            if key == "completed_at" and value == "CURRENT_TIMESTAMP":
                assignments.append("completed_at = CURRENT_TIMESTAMP")
            else:
                assignments.append(f"{key} = ?")
                values.append(value)

        assignments.append("updated_at = CURRENT_TIMESTAMP")
        values.append(analysis_id)

        connection.execute(
            f"""
            UPDATE project_analyses
            SET {", ".join(assignments)}
            WHERE id = ?
            """,
            values,
        )

        if status in {"recovered", "needs_human_review", "failed", "baseline_already_passing"}:
            connection.execute(
                """
                UPDATE uploaded_projects
                SET status = ?
                WHERE project_id = (
                    SELECT project_id FROM project_analyses WHERE id = ?
                )
                """,
                (status, analysis_id),
            )

        connection.commit()
    finally:
        connection.close()


def get_project_analysis(project_id):
    """Return the latest analysis, its project and its timeline."""
    connection = get_connection()
    try:
        row = connection.execute(
            """
            SELECT * FROM project_analyses
            WHERE project_id = ?
            ORDER BY id DESC LIMIT 1
            """,
            (project_id,),
        ).fetchone()

        if not row:
            return None

        result = dict(row)

        import json
        try:
            result["files_modified"] = json.loads(
                result.pop("files_modified_json") or "[]"
            )
        except (ValueError, TypeError):
            result["files_modified"] = []

        events = connection.execute(
            """
            SELECT step_key, label, status, details, created_at
            FROM project_analysis_events
            WHERE analysis_id = ?
            ORDER BY id
            """,
            (result["id"],),
        ).fetchall()

        result["timeline"] = [dict(event) for event in events]
        return result
    finally:
        connection.close()

