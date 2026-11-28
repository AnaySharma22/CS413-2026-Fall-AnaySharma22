"""Replaceable in-memory store with snapshot list cursors and a process lock."""

from __future__ import annotations

import base64
import copy
import json
import threading
import uuid
from collections import OrderedDict
from datetime import datetime, timezone

from .config import Limits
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
    """Parse If-Match for an existing record. Missing header → 428."""
    if value is None or value.strip() == "":
        raise precondition_required()
    text = value.strip()
    digits = text[1:-1] if len(text) >= 3 and text[0] == text[-1] == '"' else ""
    if not (digits.isascii() and digits.isdigit()):
        raise invalid_request('If-Match must be a quoted decimal revision, for example "3"')
    return int(digits)


class MemoryStore:
    """Dicts keyed by id. Insertion order is creation order and is never changed by updates."""

    def __init__(self, limits: Limits | None = None):
        self.limits = limits or Limits()
        self._lock = threading.RLock()
        self.programs: dict[str, dict] = {}
        self.collections: dict[str, dict] = {}
        self._snapshots: OrderedDict[str, list[dict]] = OrderedDict()

    # --- programs ---------------------------------------------------------

    def create_program(self, name: str, source: str, description: str) -> dict:
        with self._lock:
            if len(self.programs) >= self.limits.max_programs:
                raise capacity_limit("program capacity limit reached")
            self._ensure_unique_program_name(name)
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
            self.programs[record["id"]] = record
            return copy.deepcopy(record)

    def get_program(self, program_id: str) -> dict:
        with self._lock:
            record = self.programs.get(program_id)
            if record is None:
                raise not_found("program not found")
            return copy.deepcopy(record)

    def update_program(self, program_id: str, name: str, source: str,
                       description: str, expected_revision: int) -> dict:
        with self._lock:
            record = self.programs.get(program_id)
            if record is None:
                raise not_found("program not found")
            if record["revision"] != expected_revision:
                raise revision_conflict(record["revision"])
            self._ensure_unique_program_name(name, ignore_id=program_id)
            record["name"] = name
            record["source"] = source
            record["description"] = description
            record["updated_at"] = utc_now()
            record["revision"] += 1
            return copy.deepcopy(record)

    def delete_program(self, program_id: str, expected_revision: int) -> None:
        with self._lock:
            record = self.programs.get(program_id)
            if record is None:
                raise not_found("program not found")
            if record["revision"] != expected_revision:
                raise revision_conflict(record["revision"])
            del self.programs[program_id]

    def list_programs(self, limit: int, cursor: str | None) -> tuple[list[dict], str | None]:
        with self._lock:
            return self._list("program", self._ordered(self.programs), limit, cursor)

    # --- collections ------------------------------------------------------

    def create_collection(self, name: str, description: str) -> dict:
        with self._lock:
            if len(self.collections) >= self.limits.max_collections:
                raise capacity_limit("collection capacity limit reached")
            self._ensure_unique_collection_name(name)
            now = utc_now()
            record = {
                "id": new_id(),
                "name": name,
                "description": description,
                "created_at": now,
                "updated_at": now,
                "revision": 1,
                "cases": [],
            }
            self.collections[record["id"]] = record
            return copy.deepcopy(record)

    def get_collection(self, collection_id: str) -> dict:
        with self._lock:
            record = self.collections.get(collection_id)
            if record is None:
                raise not_found("collection not found")
            return copy.deepcopy(record)

    def update_collection(self, collection_id: str, name: str, description: str,
                          expected_revision: int) -> dict:
        with self._lock:
            record = self.collections.get(collection_id)
            if record is None:
                raise not_found("collection not found")
            if record["revision"] != expected_revision:
                raise revision_conflict(record["revision"])
            self._ensure_unique_collection_name(name, ignore_id=collection_id)
            record["name"] = name
            record["description"] = description
            record["updated_at"] = utc_now()
            record["revision"] += 1
            return copy.deepcopy(record)

    def delete_collection(self, collection_id: str, expected_revision: int) -> None:
        with self._lock:
            record = self.collections.get(collection_id)
            if record is None:
                raise not_found("collection not found")
            if record["revision"] != expected_revision:
                raise revision_conflict(record["revision"])
            del self.collections[collection_id]

    def list_collections(self, limit: int, cursor: str | None) -> tuple[list[dict], str | None]:
        with self._lock:
            return self._list("collection", self._ordered(self.collections), limit, cursor)

    def add_case(self, collection_id: str, case: dict, expected_revision: int) -> dict:
        with self._lock:
            record = self._collection_for_mutation(collection_id, expected_revision)
            if len(record["cases"]) >= self.limits.max_cases_per_collection:
                raise capacity_limit("case capacity limit reached")
            self._ensure_unique_case_name(record, case["name"])
            case_record = {
                "id": new_id(),
                "name": case["name"],
                "source": case["source"],
                "expected": copy.deepcopy(case["expected"]),
                "description": case["description"],
            }
            record["cases"].append(case_record)
            record["updated_at"] = utc_now()
            record["revision"] += 1
            return copy.deepcopy(record)

    def update_case(self, collection_id: str, case_id: str, case: dict,
                    expected_revision: int) -> dict:
        with self._lock:
            record = self._collection_for_mutation(collection_id, expected_revision, case_id)
            index = self._case_index(record, case_id)
            self._ensure_unique_case_name(record, case["name"], ignore_id=case_id)
            existing = record["cases"][index]
            record["cases"][index] = {
                "id": existing["id"],
                "name": case["name"],
                "source": case["source"],
                "expected": copy.deepcopy(case["expected"]),
                "description": case["description"],
            }
            record["updated_at"] = utc_now()
            record["revision"] += 1
            return copy.deepcopy(record)

    def delete_case(self, collection_id: str, case_id: str, expected_revision: int) -> dict:
        with self._lock:
            record = self._collection_for_mutation(collection_id, expected_revision, case_id)
            index = self._case_index(record, case_id)
            del record["cases"][index]
            record["updated_at"] = utc_now()
            record["revision"] += 1
            return copy.deepcopy(record)

    # --- helpers ----------------------------------------------------------

    def _collection_for_mutation(self, collection_id: str, expected_revision: int,
                                 case_id: str | None = None) -> dict:
        record = self.collections.get(collection_id)
        if record is None:
            raise not_found("collection not found")
        if case_id is not None:
            self._case_index(record, case_id)
        if record["revision"] != expected_revision:
            raise revision_conflict(record["revision"])
        return record

    def _case_index(self, record: dict, case_id: str) -> int:
        for index, case in enumerate(record["cases"]):
            if case["id"] == case_id:
                return index
        raise not_found("case not found")

    def _ordered(self, table: dict[str, dict]) -> list[dict]:
        return [copy.deepcopy(record) for record in table.values()]

    def _list(self, kind: str, ordered: list[dict], limit: int,
              cursor: str | None) -> tuple[list[dict], str | None]:
        if cursor is None:
            offset = 0
            snapshot_id = None
            if len(ordered) > limit:
                snapshot_id = new_id()
                self._snapshots[snapshot_id] = ordered
                while len(self._snapshots) > self.limits.max_snapshots:
                    self._snapshots.popitem(last=False)
        else:
            snapshot_id, offset = self._decode_cursor(kind, cursor)
            snapshot = self._snapshots.get(snapshot_id)
            if snapshot is None:
                raise invalid_request("cursor is unknown or expired")
            ordered = snapshot
        page = ordered[offset: offset + limit]
        next_offset = offset + len(page)
        next_cursor = (
            None if next_offset >= len(ordered) else self._encode_cursor(kind, snapshot_id, next_offset)
        )
        return copy.deepcopy(page), next_cursor

    def _encode_cursor(self, kind: str, snapshot_id: str, offset: int) -> str:
        payload = json.dumps({"k": kind, "s": snapshot_id, "o": offset}, separators=(",", ":"))
        return base64.urlsafe_b64encode(payload.encode("utf-8")).decode("ascii")

    def _decode_cursor(self, kind: str, cursor: str) -> tuple[str, int]:
        try:
            raw = base64.urlsafe_b64decode(cursor.encode("ascii"))
            payload = json.loads(raw.decode("utf-8"))
            if payload.get("k") != kind:
                raise ValueError("kind mismatch")
            snapshot_id = payload["s"]
            offset = int(payload["o"])
            if offset < 0 or not isinstance(snapshot_id, str):
                raise ValueError("bad cursor")
            return snapshot_id, offset
        except Exception as error:
            raise invalid_request("cursor is invalid") from error

    def _ensure_unique_program_name(self, name: str, ignore_id: str | None = None) -> None:
        for record in self.programs.values():
            if record["id"] != ignore_id and record["name"] == name:
                raise duplicate_name(f"program name {name!r} already exists")

    def _ensure_unique_collection_name(self, name: str, ignore_id: str | None = None) -> None:
        for record in self.collections.values():
            if record["id"] != ignore_id and record["name"] == name:
                raise duplicate_name(f"collection name {name!r} already exists")

    def _ensure_unique_case_name(self, collection: dict, name: str,
                                 ignore_id: str | None = None) -> None:
        for case in collection["cases"]:
            if case["id"] != ignore_id and case["name"] == name:
                raise duplicate_name(f"case name {name!r} already exists in this collection")
