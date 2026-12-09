"""Durable per-user library store backed by SQLite."""

from __future__ import annotations

import base64
import copy
import json
import uuid
from datetime import datetime, timezone

from .config import Limits
from .db import Database
from .errors import (
    capacity_limit,
    duplicate_name,
    invalid_request,
    not_found,
    precondition_required,
    revision_conflict,
)


def utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"


def new_id() -> str:
    return uuid.uuid4().hex


def etag(revision: int) -> str:
    return f'"{revision}"'


def parse_if_match(value: str | None) -> int:
    if value is None or value.strip() == "":
        raise precondition_required()
    text = value.strip()
    digits = text[1:-1] if len(text) >= 3 and text[0] == text[-1] == '"' else ""
    if not (digits.isascii() and digits.isdigit()):
        raise invalid_request('If-Match must be a quoted decimal revision, for example "3"')
    return int(digits)


class SqliteStore:
    def __init__(self, db: Database, limits: Limits | None = None):
        self.db = db
        self.limits = limits or Limits()

    # --- programs ---------------------------------------------------------

    def create_program(self, owner_id: str, name: str, source: str, description: str) -> dict:
        with self.db.lock():
            self._ensure_program_capacity(owner_id)
            self._ensure_unique_program_name(owner_id, name)
            now = utc_now()
            record = {
                "id": new_id(),
                "name": name,
                "source": source,
                "description": description,
                "created_at": now,
                "updated_at": now,
                "revision": 1,
            }
            self.db.begin()
            try:
                self.db.execute(
                    "INSERT INTO programs(id, owner_id, name, source, description, "
                    "created_at, updated_at, revision) VALUES (?, ?, ?, ?, ?, ?, ?, 1)",
                    (record["id"], owner_id, name, source, description, now, now),
                )
                self.db.commit()
            except Exception:
                self.db.rollback()
                raise
            return record

    def get_program(self, owner_id: str, program_id: str) -> dict:
        with self.db.lock():
            row = self.db.execute(
                "SELECT id, name, source, description, created_at, updated_at, revision "
                "FROM programs WHERE id = ? AND owner_id = ?",
                (program_id, owner_id),
            ).fetchone()
            if row is None:
                raise not_found("program not found")
            return dict(row)

    def update_program(self, owner_id: str, program_id: str, name: str, source: str,
                       description: str, expected_revision: int) -> dict:
        with self.db.lock():
            self.db.begin()
            try:
                row = self.db.execute(
                    "SELECT revision FROM programs WHERE id = ? AND owner_id = ?",
                    (program_id, owner_id),
                ).fetchone()
                if row is None:
                    raise not_found("program not found")
                if int(row["revision"]) != expected_revision:
                    raise revision_conflict(int(row["revision"]))
                self._ensure_unique_program_name(owner_id, name, ignore_id=program_id)
                now = utc_now()
                self.db.execute(
                    "UPDATE programs SET name = ?, source = ?, description = ?, "
                    "updated_at = ?, revision = revision + 1 WHERE id = ? AND owner_id = ?",
                    (name, source, description, now, program_id, owner_id),
                )
                self.db.commit()
            except Exception:
                self.db.rollback()
                raise
            return self.get_program(owner_id, program_id)

    def delete_program(self, owner_id: str, program_id: str, expected_revision: int) -> None:
        with self.db.lock():
            self.db.begin()
            try:
                row = self.db.execute(
                    "SELECT revision FROM programs WHERE id = ? AND owner_id = ?",
                    (program_id, owner_id),
                ).fetchone()
                if row is None:
                    raise not_found("program not found")
                if int(row["revision"]) != expected_revision:
                    raise revision_conflict(int(row["revision"]))
                self.db.execute(
                    "DELETE FROM programs WHERE id = ? AND owner_id = ?",
                    (program_id, owner_id),
                )
                self.db.commit()
            except Exception:
                self.db.rollback()
                raise

    def list_programs(self, owner_id: str, limit: int, cursor: str | None) -> tuple[list[dict], str | None]:
        with self.db.lock():
            rows = self.db.execute(
                "SELECT id, name, source, description, created_at, updated_at, revision "
                "FROM programs WHERE owner_id = ? ORDER BY created_at ASC, id ASC",
                (owner_id,),
            ).fetchall()
            ordered = [dict(row) for row in rows]
            return self._list(owner_id, "program", ordered, limit, cursor)

    # --- collections ------------------------------------------------------

    def create_collection(self, owner_id: str, name: str, description: str) -> dict:
        with self.db.lock():
            self._ensure_collection_capacity(owner_id)
            self._ensure_unique_collection_name(owner_id, name)
            now = utc_now()
            collection_id = new_id()
            self.db.begin()
            try:
                self.db.execute(
                    "INSERT INTO collections(id, owner_id, name, description, "
                    "created_at, updated_at, revision) VALUES (?, ?, ?, ?, ?, ?, 1)",
                    (collection_id, owner_id, name, description, now, now),
                )
                self.db.commit()
            except Exception:
                self.db.rollback()
                raise
            return self.get_collection(owner_id, collection_id)

    def get_collection(self, owner_id: str, collection_id: str) -> dict:
        with self.db.lock():
            row = self.db.execute(
                "SELECT id, name, description, created_at, updated_at, revision "
                "FROM collections WHERE id = ? AND owner_id = ?",
                (collection_id, owner_id),
            ).fetchone()
            if row is None:
                raise not_found("collection not found")
            record = dict(row)
            record["cases"] = self._cases_for(collection_id)
            return record

    def update_collection(self, owner_id: str, collection_id: str, name: str,
                          description: str, expected_revision: int) -> dict:
        with self.db.lock():
            self.db.begin()
            try:
                row = self.db.execute(
                    "SELECT revision FROM collections WHERE id = ? AND owner_id = ?",
                    (collection_id, owner_id),
                ).fetchone()
                if row is None:
                    raise not_found("collection not found")
                if int(row["revision"]) != expected_revision:
                    raise revision_conflict(int(row["revision"]))
                self._ensure_unique_collection_name(owner_id, name, ignore_id=collection_id)
                now = utc_now()
                self.db.execute(
                    "UPDATE collections SET name = ?, description = ?, updated_at = ?, "
                    "revision = revision + 1 WHERE id = ? AND owner_id = ?",
                    (name, description, now, collection_id, owner_id),
                )
                self.db.commit()
            except Exception:
                self.db.rollback()
                raise
            return self.get_collection(owner_id, collection_id)

    def delete_collection(self, owner_id: str, collection_id: str, expected_revision: int) -> None:
        with self.db.lock():
            self.db.begin()
            try:
                row = self.db.execute(
                    "SELECT revision FROM collections WHERE id = ? AND owner_id = ?",
                    (collection_id, owner_id),
                ).fetchone()
                if row is None:
                    raise not_found("collection not found")
                if int(row["revision"]) != expected_revision:
                    raise revision_conflict(int(row["revision"]))
                self.db.execute(
                    "DELETE FROM collections WHERE id = ? AND owner_id = ?",
                    (collection_id, owner_id),
                )
                self.db.commit()
            except Exception:
                self.db.rollback()
                raise

    def list_collections(self, owner_id: str, limit: int, cursor: str | None) -> tuple[list[dict], str | None]:
        with self.db.lock():
            rows = self.db.execute(
                "SELECT id, name, description, created_at, updated_at, revision "
                "FROM collections WHERE owner_id = ? ORDER BY created_at ASC, id ASC",
                (owner_id,),
            ).fetchall()
            ordered = []
            for row in rows:
                record = dict(row)
                record["cases"] = self._cases_for(record["id"])
                ordered.append(record)
            return self._list(owner_id, "collection", ordered, limit, cursor)

    def add_case(self, owner_id: str, collection_id: str, case: dict, expected_revision: int) -> dict:
        with self.db.lock():
            self.db.begin()
            try:
                record = self._collection_for_mutation(owner_id, collection_id, expected_revision)
                count = self.db.execute(
                    "SELECT COUNT(*) AS n FROM cases WHERE collection_id = ?",
                    (collection_id,),
                ).fetchone()["n"]
                if int(count) >= self.limits.max_cases_per_collection:
                    raise capacity_limit("case capacity limit reached")
                self._ensure_unique_case_name(collection_id, case["name"])
                case_id = new_id()
                now = utc_now()
                self.db.execute(
                    "INSERT INTO cases(id, collection_id, owner_id, position, name, source, "
                    "expected_json, description) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                    (
                        case_id, collection_id, owner_id, int(count), case["name"],
                        case["source"], json.dumps(case["expected"], separators=(",", ":")),
                        case["description"],
                    ),
                )
                self.db.execute(
                    "UPDATE collections SET updated_at = ?, revision = revision + 1 "
                    "WHERE id = ? AND owner_id = ?",
                    (now, collection_id, owner_id),
                )
                self.db.commit()
            except Exception:
                self.db.rollback()
                raise
            return self.get_collection(owner_id, collection_id)

    def update_case(self, owner_id: str, collection_id: str, case_id: str, case: dict,
                    expected_revision: int) -> dict:
        with self.db.lock():
            self.db.begin()
            try:
                self._collection_for_mutation(owner_id, collection_id, expected_revision, case_id)
                self._ensure_unique_case_name(collection_id, case["name"], ignore_id=case_id)
                now = utc_now()
                self.db.execute(
                    "UPDATE cases SET name = ?, source = ?, expected_json = ?, description = ? "
                    "WHERE id = ? AND collection_id = ?",
                    (
                        case["name"], case["source"],
                        json.dumps(case["expected"], separators=(",", ":")),
                        case["description"], case_id, collection_id,
                    ),
                )
                self.db.execute(
                    "UPDATE collections SET updated_at = ?, revision = revision + 1 "
                    "WHERE id = ? AND owner_id = ?",
                    (now, collection_id, owner_id),
                )
                self.db.commit()
            except Exception:
                self.db.rollback()
                raise
            return self.get_collection(owner_id, collection_id)

    def delete_case(self, owner_id: str, collection_id: str, case_id: str,
                    expected_revision: int) -> dict:
        with self.db.lock():
            self.db.begin()
            try:
                self._collection_for_mutation(owner_id, collection_id, expected_revision, case_id)
                pos = self.db.execute(
                    "SELECT position FROM cases WHERE id = ? AND collection_id = ?",
                    (case_id, collection_id),
                ).fetchone()["position"]
                self.db.execute(
                    "DELETE FROM cases WHERE id = ? AND collection_id = ?",
                    (case_id, collection_id),
                )
                self.db.execute(
                    "UPDATE cases SET position = position - 1 "
                    "WHERE collection_id = ? AND position > ?",
                    (collection_id, pos),
                )
                now = utc_now()
                self.db.execute(
                    "UPDATE collections SET updated_at = ?, revision = revision + 1 "
                    "WHERE id = ? AND owner_id = ?",
                    (now, collection_id, owner_id),
                )
                self.db.commit()
            except Exception:
                self.db.rollback()
                raise
            return self.get_collection(owner_id, collection_id)

    # --- helpers ----------------------------------------------------------

    def _cases_for(self, collection_id: str) -> list[dict]:
        rows = self.db.execute(
            "SELECT id, name, source, expected_json, description FROM cases "
            "WHERE collection_id = ? ORDER BY position ASC",
            (collection_id,),
        ).fetchall()
        cases = []
        for row in rows:
            cases.append(
                {
                    "id": row["id"],
                    "name": row["name"],
                    "source": row["source"],
                    "expected": json.loads(row["expected_json"]),
                    "description": row["description"],
                }
            )
        return cases

    def _collection_for_mutation(self, owner_id: str, collection_id: str,
                                 expected_revision: int, case_id: str | None = None):
        row = self.db.execute(
            "SELECT revision FROM collections WHERE id = ? AND owner_id = ?",
            (collection_id, owner_id),
        ).fetchone()
        if row is None:
            raise not_found("collection not found")
        if case_id is not None:
            case = self.db.execute(
                "SELECT 1 FROM cases WHERE id = ? AND collection_id = ?",
                (case_id, collection_id),
            ).fetchone()
            if case is None:
                raise not_found("case not found")
        if int(row["revision"]) != expected_revision:
            raise revision_conflict(int(row["revision"]))
        return row

    def _list(self, owner_id: str, kind: str, ordered: list[dict], limit: int,
              cursor: str | None) -> tuple[list[dict], str | None]:
        if cursor is None:
            offset = 0
            snapshot_id = None
            if len(ordered) > limit:
                snapshot_id = new_id()
                self._prune_snapshots(owner_id)
                self.db.execute(
                    "INSERT INTO list_snapshots(id, owner_id, kind, created_at, payload_json) "
                    "VALUES (?, ?, ?, ?, ?)",
                    (snapshot_id, owner_id, kind, utc_now(),
                     json.dumps(ordered, separators=(",", ":"))),
                )
        else:
            snapshot_id, offset = self._decode_cursor(owner_id, kind, cursor)
            row = self.db.execute(
                "SELECT payload_json FROM list_snapshots WHERE id = ? AND owner_id = ? AND kind = ?",
                (snapshot_id, owner_id, kind),
            ).fetchone()
            if row is None:
                raise invalid_request("cursor is unknown or expired")
            ordered = json.loads(row["payload_json"])
        page = copy.deepcopy(ordered[offset: offset + limit])
        next_offset = offset + len(page)
        next_cursor = (
            None if next_offset >= len(ordered)
            else self._encode_cursor(owner_id, kind, snapshot_id, next_offset)
        )
        return page, next_cursor

    def _prune_snapshots(self, owner_id: str) -> None:
        rows = self.db.execute(
            "SELECT id FROM list_snapshots WHERE owner_id = ? ORDER BY created_at ASC",
            (owner_id,),
        ).fetchall()
        excess = len(rows) - self.limits.max_snapshots_per_user + 1
        for row in rows[: max(0, excess)]:
            self.db.execute("DELETE FROM list_snapshots WHERE id = ?", (row["id"],))

    def _encode_cursor(self, owner_id: str, kind: str, snapshot_id: str, offset: int) -> str:
        payload = json.dumps(
            {"u": owner_id, "k": kind, "s": snapshot_id, "o": offset},
            separators=(",", ":"),
        )
        return base64.urlsafe_b64encode(payload.encode("utf-8")).decode("ascii")

    def _decode_cursor(self, owner_id: str, kind: str, cursor: str) -> tuple[str, int]:
        try:
            raw = base64.urlsafe_b64decode(cursor.encode("ascii"))
            payload = json.loads(raw.decode("utf-8"))
            if payload.get("u") != owner_id or payload.get("k") != kind:
                raise ValueError("scope mismatch")
            snapshot_id = payload["s"]
            offset = int(payload["o"])
            if offset < 0 or not isinstance(snapshot_id, str):
                raise ValueError("bad cursor")
            return snapshot_id, offset
        except Exception as error:
            raise invalid_request("cursor is invalid") from error

    def _ensure_program_capacity(self, owner_id: str) -> None:
        n = self.db.execute(
            "SELECT COUNT(*) AS n FROM programs WHERE owner_id = ?", (owner_id,)
        ).fetchone()["n"]
        if int(n) >= self.limits.max_programs_per_user:
            raise capacity_limit("program capacity limit reached")

    def _ensure_collection_capacity(self, owner_id: str) -> None:
        n = self.db.execute(
            "SELECT COUNT(*) AS n FROM collections WHERE owner_id = ?", (owner_id,)
        ).fetchone()["n"]
        if int(n) >= self.limits.max_collections_per_user:
            raise capacity_limit("collection capacity limit reached")

    def _ensure_unique_program_name(self, owner_id: str, name: str, ignore_id: str | None = None) -> None:
        row = self.db.execute(
            "SELECT id FROM programs WHERE owner_id = ? AND name = ?",
            (owner_id, name),
        ).fetchone()
        if row and row["id"] != ignore_id:
            raise duplicate_name(f"program name {name!r} already exists")

    def _ensure_unique_collection_name(self, owner_id: str, name: str, ignore_id: str | None = None) -> None:
        row = self.db.execute(
            "SELECT id FROM collections WHERE owner_id = ? AND name = ?",
            (owner_id, name),
        ).fetchone()
        if row and row["id"] != ignore_id:
            raise duplicate_name(f"collection name {name!r} already exists")

    def _ensure_unique_case_name(self, collection_id: str, name: str, ignore_id: str | None = None) -> None:
        row = self.db.execute(
            "SELECT id FROM cases WHERE collection_id = ? AND name = ?",
            (collection_id, name),
        ).fetchone()
        if row and row["id"] != ignore_id:
            raise duplicate_name(f"case name {name!r} already exists in this collection")
