"""Library business operations, scoped to a verified account ID."""

from __future__ import annotations

from typing import Callable

from . import validate
from .config import Limits
from .errors import not_found
from .store import SqliteStore, parse_if_match

BodyLoader = Callable[[], object]


class DatabaseService:
    def __init__(self, store: SqliteStore, limits: Limits | None = None):
        self.limits = limits or Limits()
        self.store = store

    def create_program(self, owner_id: str, load_body: BodyLoader) -> dict:
        name, source, description = validate.program_write(load_body(), self.limits)
        return self.store.create_program(owner_id, name, source, description)

    def get_program(self, owner_id: str, program_id: str) -> dict:
        return self.store.get_program(owner_id, program_id)

    def update_program(self, owner_id: str, program_id: str, load_body: BodyLoader,
                       if_match: str | None) -> dict:
        self.store.get_program(owner_id, program_id)
        expected = parse_if_match(if_match)
        name, source, description = validate.program_write(load_body(), self.limits)
        return self.store.update_program(owner_id, program_id, name, source, description, expected)

    def delete_program(self, owner_id: str, program_id: str, if_match: str | None) -> None:
        self.store.get_program(owner_id, program_id)
        expected = parse_if_match(if_match)
        self.store.delete_program(owner_id, program_id, expected)

    def list_programs(self, owner_id: str, args) -> tuple[list[dict], str | None]:
        limit, cursor = validate.page_args(args, self.limits)
        return self.store.list_programs(owner_id, limit, cursor)

    def create_collection(self, owner_id: str, load_body: BodyLoader) -> dict:
        name, description = validate.collection_write(load_body(), self.limits)
        return self.store.create_collection(owner_id, name, description)

    def get_collection(self, owner_id: str, collection_id: str) -> dict:
        return self.store.get_collection(owner_id, collection_id)

    def update_collection(self, owner_id: str, collection_id: str, load_body: BodyLoader,
                          if_match: str | None) -> dict:
        self.store.get_collection(owner_id, collection_id)
        expected = parse_if_match(if_match)
        name, description = validate.collection_write(load_body(), self.limits)
        return self.store.update_collection(owner_id, collection_id, name, description, expected)

    def delete_collection(self, owner_id: str, collection_id: str, if_match: str | None) -> None:
        self.store.get_collection(owner_id, collection_id)
        expected = parse_if_match(if_match)
        self.store.delete_collection(owner_id, collection_id, expected)

    def list_collections(self, owner_id: str, args) -> tuple[list[dict], str | None]:
        limit, cursor = validate.page_args(args, self.limits)
        return self.store.list_collections(owner_id, limit, cursor)

    def add_case(self, owner_id: str, collection_id: str, load_body: BodyLoader,
                 if_match: str | None) -> dict:
        self.store.get_collection(owner_id, collection_id)
        expected = parse_if_match(if_match)
        case = validate.case_write(load_body(), self.limits)
        return self.store.add_case(owner_id, collection_id, case, expected)

    def update_case(self, owner_id: str, collection_id: str, case_id: str,
                    load_body: BodyLoader, if_match: str | None) -> dict:
        self._require_case(owner_id, collection_id, case_id)
        expected = parse_if_match(if_match)
        case = validate.case_write(load_body(), self.limits)
        return self.store.update_case(owner_id, collection_id, case_id, case, expected)

    def delete_case(self, owner_id: str, collection_id: str, case_id: str,
                    if_match: str | None) -> dict:
        self._require_case(owner_id, collection_id, case_id)
        expected = parse_if_match(if_match)
        return self.store.delete_case(owner_id, collection_id, case_id, expected)

    def _require_case(self, owner_id: str, collection_id: str, case_id: str) -> None:
        collection = self.store.get_collection(owner_id, collection_id)
        if not any(case["id"] == case_id for case in collection["cases"]):
            raise not_found("case not found")
