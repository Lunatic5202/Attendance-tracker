"""Persist non-sensitive operational results across worker/container restarts."""
from datetime import datetime, timezone
import logging
from uuid import uuid4

from backend import database as db

log = logging.getLogger("operations")


def _now():
    return datetime.now(timezone.utc).isoformat()


def start(task):
    attempt = uuid4().hex
    try:
        with db.get_conn() as conn:
            conn.execute(
                """INSERT INTO operations_sync(task, attempt_id, status, started_at)
                   VALUES (?, ?, 'running', ?)
                   ON CONFLICT(task) DO UPDATE SET attempt_id=excluded.attempt_id,
                     status=excluded.status, started_at=excluded.started_at, finished_at=NULL""",
                (task, attempt, _now()),
            )
    except Exception:
        # Telemetry must not stop a backup.
        log.exception("Could not persist operation start")
    return attempt


def finish(task, attempt, status):
    finished = _now()
    try:
        with db.get_conn() as conn:
            conn.execute(
                """UPDATE operations_sync SET status=?, finished_at=?,
                   last_success_at=CASE WHEN ?='success' THEN ? ELSE last_success_at END
                   WHERE task=? AND attempt_id=?""",
                (status, finished, status, finished, task, attempt),
            )
    except Exception:
        log.exception("Could not persist operation finish")


def run(task, action):
    attempt = start(task)
    try:
        result = action()
    except Exception:
        finish(task, attempt, "failed")
        raise
    status = "success" if result.get("ok") else "disabled" if result.get("disabled") else "failed"
    finish(task, attempt, status)
    return result


def status():
    with db.get_conn() as conn:
        rows = conn.execute(
            "SELECT task, status, started_at, finished_at, last_success_at FROM operations_sync"
        ).fetchall()
    return {row["task"]: dict(row) for row in rows}


def database_ok():
    try:
        with db.get_conn() as conn:
            conn.execute("SELECT 1").fetchone()
        return True
    except Exception:
        return False
