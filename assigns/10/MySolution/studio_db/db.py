"""SQLite connection helpers, schema, and backup/restore."""

from __future__ import annotations

import sqlite3
import threading
from pathlib import Path

SCHEMA_VERSION = 2

# Rows that are only meaningful for the running service. Backups drop them so
# a backup never carries session verifiers, and a restore never revives a
# session (or CSRF context, or throttle state) that was revoked after the
# backup was taken. Restoring therefore signs every user out.
EPHEMERAL_TABLES = ("sessions", "csrf_contexts", "auth_attempts", "list_snapshots")

SCHEMA_SQL = """
PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS meta (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS accounts (
    id TEXT PRIMARY KEY,
    username_normalized TEXT NOT NULL UNIQUE,
    username_display TEXT NOT NULL,
    password_verifier TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS sessions (
    token_hash TEXT PRIMARY KEY,
    account_id TEXT NOT NULL REFERENCES accounts(id) ON DELETE CASCADE,
    created_at TEXT NOT NULL,
    last_activity TEXT NOT NULL,
    idle_expires_at TEXT NOT NULL,
    absolute_expires_at TEXT NOT NULL,
    revoked INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS csrf_contexts (
    token_hash TEXT PRIMARY KEY,
    account_id TEXT REFERENCES accounts(id) ON DELETE CASCADE,
    session_hash TEXT,
    created_at TEXT NOT NULL,
    expires_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS auth_attempts (
    key TEXT PRIMARY KEY,
    failures INTEGER NOT NULL DEFAULT 0,
    window_started TEXT NOT NULL,
    locked_until TEXT
);

CREATE TABLE IF NOT EXISTS programs (
    id TEXT PRIMARY KEY,
    owner_id TEXT NOT NULL REFERENCES accounts(id) ON DELETE CASCADE,
    name TEXT NOT NULL,
    source TEXT NOT NULL,
    description TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    revision INTEGER NOT NULL,
    UNIQUE (owner_id, name)
);

CREATE TABLE IF NOT EXISTS collections (
    id TEXT PRIMARY KEY,
    owner_id TEXT NOT NULL REFERENCES accounts(id) ON DELETE CASCADE,
    name TEXT NOT NULL,
    description TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    revision INTEGER NOT NULL,
    UNIQUE (owner_id, name)
);

CREATE TABLE IF NOT EXISTS cases (
    id TEXT PRIMARY KEY,
    collection_id TEXT NOT NULL REFERENCES collections(id) ON DELETE CASCADE,
    owner_id TEXT NOT NULL REFERENCES accounts(id) ON DELETE CASCADE,
    position INTEGER NOT NULL,
    name TEXT NOT NULL,
    source TEXT NOT NULL,
    expected_json TEXT NOT NULL,
    description TEXT NOT NULL,
    UNIQUE (collection_id, name),
    UNIQUE (collection_id, position)
);

CREATE TABLE IF NOT EXISTS list_snapshots (
    id TEXT PRIMARY KEY,
    owner_id TEXT NOT NULL REFERENCES accounts(id) ON DELETE CASCADE,
    kind TEXT NOT NULL,
    created_at TEXT NOT NULL,
    payload_json TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_programs_owner_created ON programs(owner_id, created_at, id);
CREATE INDEX IF NOT EXISTS idx_collections_owner_created ON collections(owner_id, created_at, id);
CREATE INDEX IF NOT EXISTS idx_cases_collection_position ON cases(collection_id, position);
CREATE INDEX IF NOT EXISTS idx_sessions_account ON sessions(account_id);
CREATE INDEX IF NOT EXISTS idx_snapshots_owner ON list_snapshots(owner_id, created_at);
"""


class Database:
    def __init__(self, path: Path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        # One shared connection. All access goes through self._lock.
        self._conn = sqlite3.connect(
            self.path,
            check_same_thread=False,
            isolation_level=None,  # autocommit; we use explicit BEGIN
        )
        self._conn.row_factory = sqlite3.Row
        self._conn.execute("PRAGMA foreign_keys = ON")
        self._conn.execute("PRAGMA journal_mode = WAL")
        self._conn.execute("PRAGMA synchronous = FULL")
        self._conn.execute("PRAGMA busy_timeout = 5000")
        self.migrate()

    def connect(self) -> sqlite3.Connection:
        return self._conn

    def close(self) -> None:
        with self._lock:
            if self._conn is not None:
                self._conn.close()
                self._conn = None

    def lock(self):
        return self._lock

    def migrate(self) -> None:
        with self._lock:
            conn = self.connect()
            conn.executescript(SCHEMA_SQL)
            row = conn.execute("SELECT value FROM meta WHERE key = 'schema_version'").fetchone()
            if row is None:
                conn.execute(
                    "INSERT INTO meta(key, value) VALUES ('schema_version', ?)",
                    (str(SCHEMA_VERSION),),
                )
                return
            version = int(row["value"])
            if version > SCHEMA_VERSION:
                raise RuntimeError("database schema is newer than this application")
            conn.execute("BEGIN IMMEDIATE")
            try:
                if version < 2:
                    # v2: CSRF contexts are bound to one session. Old account-bound
                    # tokens cannot be attributed to a session, so drop them.
                    columns = {r["name"] for r in conn.execute("PRAGMA table_info(csrf_contexts)")}
                    if "session_hash" not in columns:
                        conn.execute("ALTER TABLE csrf_contexts ADD COLUMN session_hash TEXT")
                    conn.execute("DELETE FROM csrf_contexts")
                conn.execute(
                    "UPDATE meta SET value = ? WHERE key = 'schema_version'",
                    (str(SCHEMA_VERSION),),
                )
                conn.execute("COMMIT")
            except Exception:
                conn.execute("ROLLBACK")
                raise

    def schema_version(self) -> int:
        row = self.execute("SELECT value FROM meta WHERE key = 'schema_version'").fetchone()
        return int(row["value"])

    def execute(self, sql: str, params=()):
        return self.connect().execute(sql, params)

    def executemany(self, sql: str, params):
        return self.connect().executemany(sql, params)

    def begin(self):
        self.connect().execute("BEGIN IMMEDIATE")

    def commit(self):
        self.connect().execute("COMMIT")

    def rollback(self):
        try:
            self.connect().execute("ROLLBACK")
        except sqlite3.Error:
            pass

    def integrity_check(self) -> str:
        row = self.connect().execute("PRAGMA integrity_check").fetchone()
        return row[0]

    def backup_to(self, destination: Path) -> None:
        """Online backup via the SQLite backup API, minus session material."""
        destination = Path(destination)
        destination.parent.mkdir(parents=True, exist_ok=True)
        with self._lock:
            src = self.connect()
            dest = sqlite3.connect(destination)
            try:
                src.backup(dest)
            finally:
                dest.close()
        _scrub_ephemeral(destination)


def _scrub_ephemeral(path: Path) -> None:
    """Delete session/CSRF/throttle rows and VACUUM so no copy remains in free pages."""
    conn = sqlite3.connect(path, isolation_level=None)
    try:
        conn.execute("PRAGMA journal_mode = DELETE")
        tables = {
            row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")
        }
        conn.execute("BEGIN IMMEDIATE")
        for table in EPHEMERAL_TABLES:
            if table in tables:
                conn.execute(f"DELETE FROM {table}")
        conn.execute("COMMIT")
        conn.execute("VACUUM")
    finally:
        conn.close()


def validate_backup(backup_path: Path) -> None:
    """Raise unless the file is an intact studio database this code can open."""
    backup_path = Path(backup_path)
    if not backup_path.is_file():
        raise FileNotFoundError(backup_path)
    probe = sqlite3.connect(f"file:{backup_path.as_posix()}?mode=ro", uri=True)
    try:
        result = probe.execute("PRAGMA integrity_check").fetchone()[0]
        if result != "ok":
            raise RuntimeError(f"backup failed integrity_check: {result}")
        tables = {
            row[0]
            for row in probe.execute("SELECT name FROM sqlite_master WHERE type='table'")
        }
        required = {"accounts", "programs", "collections", "cases", "meta"}
        missing = required - tables
        if missing:
            raise RuntimeError(f"backup missing tables: {sorted(missing)}")
        version = probe.execute(
            "SELECT value FROM meta WHERE key = 'schema_version'"
        ).fetchone()
        if version is None or int(version[0]) > SCHEMA_VERSION:
            raise RuntimeError("backup schema version is missing or newer than this application")
        fk = probe.execute("PRAGMA foreign_key_check").fetchall()
        if fk:
            raise RuntimeError(f"backup has {len(fk)} foreign-key violations")
    finally:
        probe.close()


def restore_from(backup_path: Path, database_path: Path) -> None:
    """Validate a backup, then replace the live database (service must be stopped).

    The validated copy is staged next to the live file, scrubbed of sessions and
    CSRF contexts, checked again, and only then swapped in with an atomic
    rename. Stale WAL/SHM files from the old database are removed first so
    they cannot be replayed onto the restored file.
    """
    backup_path = Path(backup_path)
    database_path = Path(database_path)
    validate_backup(backup_path)
    database_path.parent.mkdir(parents=True, exist_ok=True)
    tmp = database_path.with_suffix(".restore-tmp")
    if tmp.exists():
        tmp.unlink()
    dest = sqlite3.connect(tmp)
    src = sqlite3.connect(f"file:{backup_path.as_posix()}?mode=ro", uri=True)
    try:
        src.backup(dest)
    finally:
        src.close()
        dest.close()
    _scrub_ephemeral(tmp)
    validate_backup(tmp)
    for suffix in ("-wal", "-shm"):
        stale = Path(str(database_path) + suffix)
        if stale.exists():
            stale.unlink()
    tmp.replace(database_path)
