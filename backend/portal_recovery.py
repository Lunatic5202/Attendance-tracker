"""Restore durable portal rows from an encrypted PostgreSQL backup."""

import argparse
import io
import json
import tarfile
from pathlib import Path

from cryptography.fernet import InvalidToken

from backend import database, web_portal_storage
from backend.security import fernet


def restore_archive(encrypted_archive):
    with tarfile.open(fileobj=io.BytesIO(fernet().decrypt(encrypted_archive)), mode="r:gz") as archive:
        export = archive.getmember("attendance-data.json")
        if not export.isfile():
            raise ValueError("Backup is missing the PostgreSQL export.")
        with archive.extractfile(export) as payload:
            snapshot = json.load(payload)

    if not isinstance(snapshot, dict):
        raise ValueError("Invalid PostgreSQL export.")
    for table, fields in database.PORTAL_BACKUP_COLUMNS.items():
        if table in database.PORTAL_BACKUP_OPTIONAL:
            snapshot.setdefault(table, [])
        records = snapshot.get(table)
        if not isinstance(records, list) or any(
            not isinstance(row, dict) or set(row) != set(fields) for row in records
        ):
            raise ValueError(f"Backup does not contain a compatible {table} export.")

    tables = (*database.PORTAL_BACKUP_COLUMNS, "portal_auth_flows", "portal_sessions")
    counts = {}
    with web_portal_storage.connection() as conn:
        if database.using_postgres():
            conn.execute("LOCK TABLE " + ", ".join(tables) + " IN ACCESS EXCLUSIVE MODE")
        else:
            conn.execute("BEGIN IMMEDIATE")
        for table in tables:
            if conn.execute(f"SELECT 1 FROM {table} LIMIT 1").fetchone():
                raise ValueError("Restore requires an isolated database with empty portal tables.")
        for table, fields in database.PORTAL_BACKUP_COLUMNS.items():
            columns = ", ".join(fields)
            placeholders = ", ".join("?" for _ in fields)
            for row in snapshot[table]:
                conn.execute(f"INSERT INTO {table} ({columns}) VALUES ({placeholders})",
                             tuple(row[field] for field in fields))
            counts[table] = len(snapshot[table])
    return counts


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path, help="Encrypted attendance backup from PostgreSQL")
    args = parser.parse_args()
    if not database.using_postgres():
        parser.error("Set DATABASE_URL to an isolated recovery PostgreSQL database.")
    web_portal_storage.init()
    try:
        counts = restore_archive(args.archive.read_bytes())
    except (InvalidToken, KeyError, ValueError, tarfile.TarError) as error:
        parser.exit(1, f"Portal restore failed: {str(error) or type(error).__name__}\n")
    print(json.dumps(counts, indent=2))


if __name__ == "__main__":
    main()
