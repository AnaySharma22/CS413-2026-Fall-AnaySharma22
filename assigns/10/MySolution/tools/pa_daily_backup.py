#!/usr/bin/env python3
"""Daily backup for PythonAnywhere scheduled tasks / cron-job.org.

Usage on the server (with the project venv active, or via full venv python):

  /home/<user>/.virtualenvs/studio/bin/python \\
    /home/<user>/CS413-2026-Fall-AnaySharma22/assigns/10/MySolution/tools/pa_daily_backup.py

Keeps the newest 14 backups under STUDIO_DATA_DIR/backups.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.chdir(ROOT)

KEEP = 14


def main() -> int:
    from studio_db import AppConfig
    from studio_db.db import Database

    user = (os.environ.get("STUDIO_PA_USER") or os.environ.get("USER") or "").strip()
    if user and "STUDIO_DATA_DIR" not in os.environ:
        os.environ["STUDIO_DATA_DIR"] = f"/home/{user}/studio-data"

    config = AppConfig.from_environ()
    config.data_dir.mkdir(parents=True, exist_ok=True)
    config.backup_dir.mkdir(parents=True, exist_ok=True)

    if not config.database_path.is_file():
        print(f"no database yet at {config.database_path}; nothing to back up", flush=True)
        return 0

    from datetime import datetime, timezone

    from studio_db.db import validate_backup

    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    destination = config.backup_dir / f"studio-{stamp}.db"
    db = Database(config.database_path)
    try:
        db.backup_to(destination)
    finally:
        db.close()
    validate_backup(destination)
    print(f"wrote {destination}", flush=True)

    backups = sorted(
        config.backup_dir.glob("studio-*.db"),
        key=lambda p: p.stat().st_mtime,
        reverse=True,
    )
    for stale in backups[KEEP:]:
        stale.unlink(missing_ok=True)
        print(f"removed old backup {stale.name}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
