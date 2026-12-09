"""Backup / verify / restore / integrity helpers for the studio SQLite database.

Usage (from assigns/10/MySolution):

  .venv\\Scripts\\python tools\\backup.py backup
  .venv\\Scripts\\python tools\\backup.py verify path\\to\\backup.db
  .venv\\Scripts\\python tools\\backup.py integrity
  .venv\\Scripts\\python tools\\backup.py restore path\\to\\backup.db

Backups hold accounts (with password verifiers) and library rows, but no
sessions, CSRF contexts, or throttle state. Restoring therefore signs every
user out. Stop the studio service before restoring.
"""

from __future__ import annotations

import argparse
import sqlite3
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def main() -> None:
    from studio_db.config import AppConfig
    from studio_db.db import Database, restore_from, validate_backup

    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("backup", help="write a timestamped backup under the backup directory")
    verify = sub.add_parser("verify", help="check a backup file without changing anything")
    verify.add_argument("path", type=Path)
    sub.add_parser("integrity", help="run PRAGMA integrity_check on the live database")
    restore = sub.add_parser("restore", help="validate a backup and replace the live database")
    restore.add_argument("path", type=Path)
    args = parser.parse_args()

    config = AppConfig.from_environ()
    config.data_dir.mkdir(parents=True, exist_ok=True)
    config.backup_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")

    if args.command == "integrity":
        db = Database(config.database_path)
        result = db.integrity_check()
        db.close()
        print(result)
        raise SystemExit(0 if result == "ok" else 1)

    if args.command == "backup":
        db = Database(config.database_path)
        destination = config.backup_dir / f"studio-{stamp}.db"
        db.backup_to(destination)
        db.close()
        validate_backup(destination)
        print(f"wrote {destination}")
        print("validated: integrity_check ok, schema and foreign keys ok, no session rows")
        return

    if args.command == "verify":
        validate_backup(args.path)
        print(f"{args.path}: valid backup")
        return

    if args.command == "restore":
        print("Stop the studio service before restoring.")
        validate_backup(args.path)
        if config.database_path.exists():
            # Keep the data being replaced, in case the wrong backup was chosen.
            live = Database(config.database_path)
            safety = config.backup_dir / f"pre-restore-{stamp}.db"
            live.backup_to(safety)
            live.close()
            print(f"saved current database to {safety}")
        restore_from(args.path, config.database_path)
        db = Database(config.database_path)
        check = db.integrity_check()
        db.close()
        print(f"restored {args.path} -> {config.database_path}")
        print(f"integrity_check: {check}")
        print("All sessions were cleared; users must sign in again.")
        raise SystemExit(0 if check == "ok" else 1)


if __name__ == "__main__":
    try:
        main()
    except (OSError, RuntimeError, sqlite3.Error) as exc:
        print(f"error: {exc.__class__.__name__}: {exc}", file=sys.stderr)
        raise SystemExit(1) from None
