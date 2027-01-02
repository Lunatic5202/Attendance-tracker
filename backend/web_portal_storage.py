"""Storage owned by the BT Projects employee portal."""

import time
from contextlib import contextmanager
from uuid import uuid4

from backend import database


@contextmanager
def connection():
    conn = database.get_conn()
    try:
        yield conn
        conn.commit()
    except BaseException:
        conn.rollback()
        raise
    finally:
        conn.close()


def query(sql, *params):
    with connection() as conn:
        return [dict(row) for row in conn.execute(sql, params).fetchall()]


def first(sql, *params):
    with connection() as conn:
        row = conn.execute(sql, params).fetchone()
        return dict(row) if row else None


def write(sql, *params):
    with connection() as conn:
        return conn.execute(sql, params).rowcount


def audit_write(identity, action, employee_id, sql, *params):
    """Commit the HR change and its audit entry together."""
    with connection() as conn:
        changed = conn.execute(sql, params).rowcount
        if changed:
            conn.execute(
                """INSERT INTO portal_audit (id,actor_id,actor_email,action,employee_id,occurred_at)
                    VALUES (?,?,?,?,?,?)""",
                (str(uuid4()), identity["directory_id"], identity["email"], action, employee_id, int(time.time())),
            )
        return changed


def init():
    with connection() as conn:
        statements = (
            """CREATE TABLE IF NOT EXISTS portal_accounts (
                employee_id TEXT PRIMARY KEY, directory_id TEXT UNIQUE, email TEXT NOT NULL UNIQUE,
                invite_hash TEXT UNIQUE, invite_expires BIGINT, suspended INTEGER NOT NULL DEFAULT 0
            )""",
            """CREATE TABLE IF NOT EXISTS portal_todos (
                id TEXT PRIMARY KEY, directory_id TEXT NOT NULL, title TEXT NOT NULL,
                done INTEGER NOT NULL DEFAULT 0, created_at BIGINT NOT NULL
            )""",
            """CREATE TABLE IF NOT EXISTS portal_tasks (
                id TEXT PRIMARY KEY, employee_id TEXT NOT NULL REFERENCES portal_accounts(employee_id),
                title TEXT NOT NULL, description TEXT NOT NULL, due TEXT NOT NULL, priority TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'To do', created_at BIGINT NOT NULL
            )""",
            """CREATE TABLE IF NOT EXISTS portal_slips (
                employee_id TEXT NOT NULL REFERENCES portal_accounts(employee_id), period TEXT NOT NULL,
                payroll TEXT NOT NULL, published_at BIGINT NOT NULL, PRIMARY KEY (employee_id, period)
            )""",
            """CREATE TABLE IF NOT EXISTS portal_auth_flows (
                browser_hash TEXT NOT NULL, state_hash TEXT NOT NULL, flow TEXT NOT NULL, expires BIGINT NOT NULL,
                PRIMARY KEY (browser_hash, state_hash)
            )""",
            """CREATE TABLE IF NOT EXISTS portal_sessions (
                session_hash TEXT PRIMARY KEY, directory_id TEXT NOT NULL, email TEXT NOT NULL, expires BIGINT NOT NULL
            )""",
            """CREATE TABLE IF NOT EXISTS portal_audit (
                id TEXT PRIMARY KEY, actor_id TEXT NOT NULL, actor_email TEXT NOT NULL,
                action TEXT NOT NULL, employee_id TEXT NOT NULL, occurred_at BIGINT NOT NULL
            )""",
            """CREATE TABLE IF NOT EXISTS portal_announcements (
                id TEXT PRIMARY KEY, title TEXT NOT NULL, body TEXT NOT NULL, pinned INTEGER NOT NULL DEFAULT 0,
                author_email TEXT NOT NULL, created_at BIGINT NOT NULL
            )""",
            """CREATE TABLE IF NOT EXISTS portal_links (
                id TEXT PRIMARY KEY, title TEXT NOT NULL, category TEXT NOT NULL, url TEXT NOT NULL,
                quick INTEGER NOT NULL DEFAULT 0, created_at BIGINT NOT NULL
            )""",
            "CREATE INDEX IF NOT EXISTS portal_audit_recent ON portal_audit(occurred_at, id)",
            "CREATE INDEX IF NOT EXISTS portal_flows_expiry ON portal_auth_flows(expires)",
            "CREATE INDEX IF NOT EXISTS portal_sessions_expiry ON portal_sessions(expires)",
            "CREATE INDEX IF NOT EXISTS portal_todos_owner ON portal_todos(directory_id, created_at)",
            "CREATE INDEX IF NOT EXISTS portal_tasks_owner ON portal_tasks(employee_id, due)",
        )
        for statement in statements:
            conn.execute(statement)
