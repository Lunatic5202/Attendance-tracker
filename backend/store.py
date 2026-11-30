"""Persistence boundary for the attendance tracker.

``SQLiteStore`` is the current implementation, backed by SQLite. A future
``MongoStore`` can implement the same contract and be dropped in without
touching callers. Rows are always plain ``dict`` objects, and sensitive fields
arrive already encrypted from the business layer; the store never interprets
their contents.

Contract (:class:`Store`)
-------------------------
* ``init()``                      - create schema / run migrations.
* ``session()``                   - single-connection unit of work (commit on clean exit,
                                    rollback on exception); exposes the query methods below.
* ``employees()``                 - all employees, newest first.
* ``get_employee(id)``, ``get_employee_by_face_label(label)``,
  ``get_active_employee(id)``     - single employee lookups (``None`` if absent).
* ``max_face_label()``            - highest face label in use (``None`` if none).
* ``next_employee_id()``          - next sequential ``EMP###``.
* ``insert_employee(record)``, ``update_employee(id, sets)`` (returns refreshed row),
  ``delete_employee(id)`` (returns ``{'face_label': ...}`` or ``None``).
* ``set_face_label(id, label)``, ``set_face_available(id, value)``.
* ``active_face_labels()``        - labels for active employees.
* ``departments(active_only)``    - raw department values (listen encrypted as stored).
* ``count_active_employees()``    - active employee count.
* ``attendance_for(emp_id, date)`` - single day record (``None`` if absent).
* ``insert_attendance(record)``, ``close_attendance(row_id, check_out, hours)``.
* ``attendance_entry(emp_id, date)`` - day record joined with employee fields.
* ``attendance_by_date(date)``, ``attendance_by_employee(emp_id, limit)`` - joined lists.
* ``attendance_date_rows(date)``  - raw day rows for summaries.
* ``insert_snapshot(record)``, ``snapshots_by_date(date, emp_id)``, ``get_snapshot(id)``,
  ``purge_snapshots(before_date)`` - encrypted phone check-in snapshots.
"""

from __future__ import annotations

from typing import Any, Iterator

from backend import database as db


class Store:
    """Documented persistence contract (behaviourful implementation: SQLiteStore)."""

    def init(self) -> None:
        raise NotImplementedError

    def session(self) -> "StoreSession":
        raise NotImplementedError


class StoreSession:
    """Unit of work exposing the same query methods against one connection."""


# --------------------------------------------------------------------------
# Row helpers (each takes a connection)
# --------------------------------------------------------------------------
def _employees(conn) -> list[dict]:
    return [dict(r) for r in conn.execute("SELECT * FROM employees ORDER BY created_at DESC").fetchall()]


def _get_employee(conn, employee_id: str) -> dict | None:
    row = conn.execute("SELECT * FROM employees WHERE id = ?", (employee_id,)).fetchone()
    return dict(row) if row else None


def _get_employee_by_label(conn, label: int) -> dict | None:
    row = conn.execute("SELECT * FROM employees WHERE face_label = ?", (label,)).fetchone()
    return dict(row) if row else None


def _get_active_employee(conn, employee_id: str) -> dict | None:
    row = conn.execute("SELECT * FROM employees WHERE id = ? AND is_active = 1", (employee_id,)).fetchone()
    return dict(row) if row else None


def _max_face_label(conn) -> int | None:
    return conn.execute("SELECT MAX(face_label) AS m FROM employees").fetchone()["m"]


def _next_employee_id(conn) -> str:
    row = conn.execute("SELECT id FROM employees ORDER BY id DESC LIMIT 1").fetchone()
    if row is None:
        return "EMP001"
    try:
        num = int(row["id"].replace("EMP", "")) + 1
    except ValueError:
        num = conn.execute("SELECT COUNT(*) AS c FROM employees").fetchone()["c"] + 1
    return f"EMP{num:03d}"


def _insert_employee(conn, record: dict) -> None:
    conn.execute(
        """
        INSERT INTO employees (id, name, department, role, email, phone, category,
                               face_label, face_available, is_active, created_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            record["id"], record["name"], record["department"], record["role"], record["email"],
            record["phone"], record.get("category") or "office",
            record.get("face_label"), record.get("face_available", 0),
            record.get("is_active", 1), record["created_at"],
        ),
    )


def _update_employee(conn, employee_id: str, sets: dict) -> dict | None:
    if sets:
        columns = ", ".join(f"{key} = ?" for key in sets)
        conn.execute(f"UPDATE employees SET {columns} WHERE id = ?", [*sets.values(), employee_id])
    return _get_employee(conn, employee_id)


def _delete_employee(conn, employee_id: str) -> dict | None:
    row = conn.execute("SELECT face_label FROM employees WHERE id = ?", (employee_id,)).fetchone()
    conn.execute("DELETE FROM employees WHERE id = ?", (employee_id,))
    return dict(row) if row else None


def _set_face_label(conn, employee_id: str, label: int) -> None:
    conn.execute("UPDATE employees SET face_label = ? WHERE id = ?", (label, employee_id))


def _set_face_available(conn, employee_id: str, value: int) -> None:
    conn.execute("UPDATE employees SET face_available = ? WHERE id = ?", (value, employee_id))


def _active_face_labels(conn) -> list[int]:
    rows = conn.execute(
        "SELECT face_label FROM employees WHERE is_active = 1 AND face_label IS NOT NULL"
    ).fetchall()
    return [r["face_label"] for r in rows]


def _departments(conn, active_only: bool = False) -> list[Any]:
    where = " WHERE is_active = 1" if active_only else ""
    rows = conn.execute(f"SELECT department FROM employees{where}").fetchall()
    return [r["department"] for r in rows]


def _count_active(conn) -> int:
    return conn.execute("SELECT COUNT(*) AS c FROM employees WHERE is_active = 1").fetchone()["c"]


def _attendance_for(conn, employee_id: str, date: str) -> dict | None:
    row = conn.execute(
        "SELECT * FROM attendance WHERE employee_id = ? AND date = ?", (employee_id, date)
    ).fetchone()
    return dict(row) if row else None


def _insert_attendance(conn, record: dict) -> None:
    conn.execute(
        """
        INSERT INTO attendance (employee_id, date, check_in, check_out, hours, status, source, created_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            record["employee_id"], record["date"], record["check_in"], record["check_out"],
            record["hours"], record["status"], record["source"], record["created_at"],
        ),
    )


def _close_attendance(conn, row_id: int, check_out: str, hours: float) -> None:
    conn.execute(
        "UPDATE attendance SET check_out = ?, hours = ? WHERE id = ?", (check_out, hours, row_id)
    )


def _set_attendance_sessions(conn, row_id: int, sessions: str, check_out: str | None, hours: float) -> None:
    conn.execute(
        "UPDATE attendance SET sessions = ?, check_out = ?, hours = ? WHERE id = ?",
        (sessions, check_out, hours, row_id),
    )


def _attendance_entry(conn, employee_id: str, date: str) -> dict | None:
    row = conn.execute(
        """
        SELECT a.*, e.name, e.department, e.role
        FROM attendance a JOIN employees e ON e.id = a.employee_id
        WHERE a.employee_id = ? AND a.date = ?
        """,
        (employee_id, date),
    ).fetchone()
    return dict(row) if row else None


def _attendance_by_date(conn, date: str) -> list[dict]:
    rows = conn.execute(
        """
        SELECT a.*, e.name, e.department, e.role, e.category
        FROM attendance a JOIN employees e ON e.id = a.employee_id
        WHERE a.date = ?
        ORDER BY a.check_in, a.check_out
        """,
        (date,),
    ).fetchall()
    return [dict(r) for r in rows]


def _attendance_by_employee(conn, employee_id: str, limit: int = 60) -> list[dict]:
    rows = conn.execute(
        """
        SELECT a.*, e.name, e.department, e.role, e.category
        FROM attendance a JOIN employees e ON e.id = a.employee_id
        WHERE a.employee_id = ?
        ORDER BY a.date DESC, a.check_in DESC
        LIMIT ?
        """,
        (employee_id, limit),
    ).fetchall()
    return [dict(r) for r in rows]


def _insert_field_visit(conn, record: dict) -> None:
    conn.execute(
        """
        INSERT INTO field_visits (employee_id, date, visited_at, source, created_at)
        VALUES (?, ?, ?, ?, ?)
        """,
        (
            record["employee_id"], record["date"], record["visited_at"],
            record.get("source", "face"), record["created_at"],
        ),
    )


def _field_visits_by_date(conn, date: str) -> list[dict]:
    rows = conn.execute(
        """
        SELECT v.*, e.name, e.department, e.role, e.category
        FROM field_visits v JOIN employees e ON e.id = v.employee_id
        WHERE v.date = ?
        ORDER BY v.visited_at
        """,
        (date,),
    ).fetchall()
    return [dict(r) for r in rows]


def _field_visits_by_employee(conn, employee_id: str, limit: int = 60) -> list[dict]:
    rows = conn.execute(
        """
        SELECT v.*, e.name, e.department, e.role, e.category
        FROM field_visits v JOIN employees e ON e.id = v.employee_id
        WHERE v.employee_id = ?
        ORDER BY v.date DESC, v.visited_at DESC
        LIMIT ?
        """,
        (employee_id, limit),
    ).fetchall()
    return [dict(r) for r in rows]


def _attendance_all(conn, limit: int) -> list[dict]:
    rows = conn.execute(
        """
        SELECT a.*, e.name, e.department, e.role, e.category
        FROM attendance a JOIN employees e ON e.id = a.employee_id
        ORDER BY a.date ASC, a.check_in ASC, e.name ASC
        LIMIT ?
        """,
        (limit,),
    ).fetchall()
    return [dict(r) for r in rows]


def _field_visits_all(conn, limit: int = 5000) -> list[dict]:
    rows = conn.execute(
        """
        SELECT v.*, e.name, e.department, e.role, e.category
        FROM field_visits v JOIN employees e ON e.id = v.employee_id
        ORDER BY v.date ASC, v.visited_at ASC, e.name ASC
        LIMIT ?
        """,
        (limit,),
    ).fetchall()
    return [dict(r) for r in rows]


def _attendance_date_rows(conn, date: str) -> list[dict]:
    rows = conn.execute(
        "SELECT check_in, check_out, hours, status FROM attendance WHERE date = ?", (date,)
    ).fetchall()
    return [dict(r) for r in rows]


def _insert_snapshot(conn, record: dict) -> None:
    conn.execute(
        """
        INSERT INTO attendance_snapshots
            (employee_id, date, taken_at, source, face_detected, image, created_at)
        VALUES (?, ?, ?, ?, ?, ?, ?)
        """,
        (
            record["employee_id"], record["date"], record["taken_at"],
            record.get("source", "phone"), record.get("face_detected"),
            record["image"], record["created_at"],
        ),
    )


def _snapshots_by_date(conn, date: str, employee_id: str | None = None) -> list[dict]:
    """Snapshot metadata for a day (image column left out), oldest first."""
    sql = (
        "SELECT id, employee_id, date, taken_at, source, face_detected, created_at "
        "FROM attendance_snapshots WHERE date = ?"
    )
    params: list = [date]
    if employee_id:
        sql += " AND employee_id = ?"
        params.append(employee_id)
    rows = conn.execute(sql + " ORDER BY id", params).fetchall()
    return [dict(r) for r in rows]


def _get_snapshot(conn, snapshot_id: int) -> dict | None:
    row = conn.execute("SELECT * FROM attendance_snapshots WHERE id = ?", (snapshot_id,)).fetchone()
    return dict(row) if row else None


def _purge_snapshots(conn, before_date: str) -> None:
    conn.execute("DELETE FROM attendance_snapshots WHERE date < ?", (before_date,))


class SQLiteSession:
    """A single-connection unit of work that commits on clean exit."""

    def __init__(self, conn):
        self._conn = conn

    def __enter__(self) -> "SQLiteSession":
        return self

    def __exit__(self, exc_type, *_exc) -> None:
        try:
            if exc_type is None:
                self._conn.commit()
            else:
                self._conn.rollback()
        finally:
            self._conn.close()

    def next_employee_id(self) -> str:
        return _next_employee_id(self._conn)

    def get_active_employee(self, employee_id: str) -> dict | None:
        return _get_active_employee(self._conn, employee_id)

    def get_employee(self, employee_id: str) -> dict | None:
        return _get_employee(self._conn, employee_id)

    def attendance_for(self, employee_id: str, date: str) -> dict | None:
        return _attendance_for(self._conn, employee_id, date)

    def lock_employee_for_attendance(self, employee_id: str) -> None:
        """Serialize a scan/correction for one employee before reading state."""
        if db.using_postgres():
            self._conn.execute("SELECT id FROM employees WHERE id = ? FOR UPDATE", (employee_id,)).fetchone()
        else:
            self._conn.execute("BEGIN IMMEDIATE")

    def has_later_attendance(self, employee_id: str, after_day: str, through_day: str) -> bool:
        return self._conn.execute(
            "SELECT id FROM attendance WHERE employee_id = ? AND date > ? AND date <= ? LIMIT 1",
            (employee_id, after_day, through_day),
        ).fetchone() is not None

    def insert_attendance_correction(self, record: dict) -> None:
        self._conn.execute(
            """INSERT INTO attendance_corrections
               (employee_id, attendance_id, date, action, reason, before_state, after_state, occurred_at, actor)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            tuple(record[k] for k in ("employee_id", "attendance_id", "date", "action", "reason",
                                      "before_state", "after_state", "occurred_at", "actor")),
        )

    def latest_open_attendance(self, employee_id: str, date: str) -> dict | None:
        row = self._conn.execute(
            "SELECT * FROM attendance WHERE employee_id = ? AND date <= ? AND check_out IS NULL ORDER BY date DESC LIMIT 1",
            (employee_id, date),
        ).fetchone()
        return dict(row) if row else None

    def insert_attendance(self, record: dict) -> None:
        _insert_attendance(self._conn, record)

    def close_attendance(self, row_id: int, check_out: str, hours: float) -> None:
        _close_attendance(self._conn, row_id, check_out, hours)

    def set_attendance_sessions(self, row_id: int, sessions: str, check_out: str | None, hours: float) -> None:
        _set_attendance_sessions(self._conn, row_id, sessions, check_out, hours)

    def insert_field_visit(self, record: dict) -> None:
        _insert_field_visit(self._conn, record)


class SQLiteStore(Store):
    """SQLite implementation of the persistence contract."""

    def init(self) -> None:
        db.init_db()

    def session(self) -> Iterator[SQLiteSession]:
        return SQLiteSession(db.get_conn())

    def employees(self) -> list[dict]:
        with db.get_conn() as conn:
            return _employees(conn)

    def get_employee(self, employee_id: str) -> dict | None:
        with db.get_conn() as conn:
            return _get_employee(conn, employee_id)

    def get_employee_by_face_label(self, label: int) -> dict | None:
        with db.get_conn() as conn:
            return _get_employee_by_label(conn, label)

    def get_active_employee(self, employee_id: str) -> dict | None:
        with db.get_conn() as conn:
            return _get_active_employee(conn, employee_id)

    def max_face_label(self) -> int | None:
        with db.get_conn() as conn:
            return _max_face_label(conn)

    def next_employee_id(self) -> str:
        with db.get_conn() as conn:
            return _next_employee_id(conn)

    def insert_employee(self, record: dict) -> None:
        with db.get_conn() as conn:
            _insert_employee(conn, record)

    def update_employee(self, employee_id: str, sets: dict) -> dict | None:
        with db.get_conn() as conn:
            return _update_employee(conn, employee_id, sets)

    def delete_employee(self, employee_id: str) -> dict | None:
        with db.get_conn() as conn:
            return _delete_employee(conn, employee_id)

    def set_face_label(self, employee_id: str, label: int) -> None:
        with db.get_conn() as conn:
            _set_face_label(conn, employee_id, label)

    def set_face_available(self, employee_id: str, value: int) -> None:
        with db.get_conn() as conn:
            _set_face_available(conn, employee_id, value)

    def active_face_labels(self) -> list[int]:
        with db.get_conn() as conn:
            return _active_face_labels(conn)

    def departments(self, active_only: bool = False) -> list[Any]:
        with db.get_conn() as conn:
            return _departments(conn, active_only)

    def count_active_employees(self) -> int:
        with db.get_conn() as conn:
            return _count_active(conn)

    def attendance_for(self, employee_id: str, date: str) -> dict | None:
        with db.get_conn() as conn:
            return _attendance_for(conn, employee_id, date)

    def insert_attendance(self, record: dict) -> None:
        with db.get_conn() as conn:
            _insert_attendance(conn, record)

    def close_attendance(self, row_id: int, check_out: str, hours: float) -> None:
        with db.get_conn() as conn:
            _close_attendance(conn, row_id, check_out, hours)

    def set_attendance_sessions(self, row_id: int, sessions: str, check_out: str | None, hours: float) -> None:
        with db.get_conn() as conn:
            _set_attendance_sessions(conn, row_id, sessions, check_out, hours)

    def attendance_entry(self, employee_id: str, date: str) -> dict | None:
        with db.get_conn() as conn:
            return _attendance_entry(conn, employee_id, date)

    def attendance_by_date(self, date: str) -> list[dict]:
        with db.get_conn() as conn:
            return _attendance_by_date(conn, date)

    def attendance_by_employee(self, employee_id: str, limit: int = 60) -> list[dict]:
        with db.get_conn() as conn:
            return _attendance_by_employee(conn, employee_id, limit)

    def attendance_date_rows(self, date: str) -> list[dict]:
        with db.get_conn() as conn:
            return _attendance_date_rows(conn, date)

    def attendance_all(self, limit: int = 5000) -> list[dict]:
        with db.get_conn() as conn:
            return _attendance_all(conn, limit)

    def insert_field_visit(self, record: dict) -> None:
        with db.get_conn() as conn:
            _insert_field_visit(conn, record)

    def field_visits_by_date(self, date: str) -> list[dict]:
        with db.get_conn() as conn:
            return _field_visits_by_date(conn, date)

    def field_visits_by_employee(self, employee_id: str, limit: int = 60) -> list[dict]:
        with db.get_conn() as conn:
            return _field_visits_by_employee(conn, employee_id, limit)

    def field_visits_all(self, limit: int = 5000) -> list[dict]:
        with db.get_conn() as conn:
            return _field_visits_all(conn, limit)

    def insert_snapshot(self, record: dict) -> None:
        with db.get_conn() as conn:
            _insert_snapshot(conn, record)

    def snapshots_by_date(self, date: str, employee_id: str | None = None) -> list[dict]:
        with db.get_conn() as conn:
            return _snapshots_by_date(conn, date, employee_id)

    def get_snapshot(self, snapshot_id: int) -> dict | None:
        with db.get_conn() as conn:
            return _get_snapshot(conn, snapshot_id)

    def purge_snapshots(self, before_date: str) -> None:
        with db.get_conn() as conn:
            _purge_snapshots(conn, before_date)


store: Store = SQLiteStore()