"""Business operations on top of a Store.

Conditional writes check, in order: the record exists (404), If-Match is present
and well-formed (428/400), then the request body (415/400), then the revision
inside the store's lock (409). Bodies arrive as zero-argument loaders so the
transport can defer parsing until the record and precondition are known good.
"""

from __future__ import annotations

from typing import Callable

from . import validate
from .config import Limits
from .errors import not_found
from .interface import Store
from .store import MemoryStore, parse_if_match

BodyLoader = Callable[[], object]


class DatabaseService:
    def __init__(self, store: Store | None = None, limits: Limits | None = None):
        self.limits = limits or Limits()
        self.store: Store = store or MemoryStore(self.limits)

    def create_program(self, load_body: BodyLoader) -> dict:
        name, source, description = validate.program_write(load_body(), self.limits)
        return self.store.create_program(name, source, description)

    def get_program(self, program_id: str) -> dict:
        return self.store.get_program(program_id)

    def update_program(self, program_id: str, load_body: BodyLoader,
                       if_match: str | None) -> dict:
        self.store.get_program(program_id)
        expected = parse_if_match(if_match)
        name, source, description = validate.program_write(load_body(), self.limits)
        return self.store.update_program(program_id, name, source, description, expected)

    def delete_program(self, program_id: str, if_match: str | None) -> None:
        self.store.get_program(program_id)
        expected = parse_if_match(if_match)
        self.store.delete_program(program_id, expected)

    def list_programs(self, args) -> tuple[list[dict], str | None]:
        limit, cursor = validate.page_args(args, self.limits)
        return self.store.list_programs(limit, cursor)

    def create_collection(self, load_body: BodyLoader) -> dict:
        name, description = validate.collection_write(load_body(), self.limits)
        return self.store.create_collection(name, description)

    def get_collection(self, collection_id: str) -> dict:
        return self.store.get_collection(collection_id)

    def update_collection(self, collection_id: str, load_body: BodyLoader,
                          if_match: str | None) -> dict:
        self.store.get_collection(collection_id)
        expected = parse_if_match(if_match)
        name, description = validate.collection_write(load_body(), self.limits)
        return self.store.update_collection(collection_id, name, description, expected)

    def delete_collection(self, collection_id: str, if_match: str | None) -> None:
        self.store.get_collection(collection_id)
        expected = parse_if_match(if_match)
        self.store.delete_collection(collection_id, expected)

    def list_collections(self, args) -> tuple[list[dict], str | None]:
        limit, cursor = validate.page_args(args, self.limits)
        return self.store.list_collections(limit, cursor)

    def add_case(self, collection_id: str, load_body: BodyLoader,
                 if_match: str | None) -> dict:
        self.store.get_collection(collection_id)
        expected = parse_if_match(if_match)
        case = validate.case_write(load_body(), self.limits)
        return self.store.add_case(collection_id, case, expected)

    def update_case(self, collection_id: str, case_id: str, load_body: BodyLoader,
                    if_match: str | None) -> dict:
        self._require_case(collection_id, case_id)
        expected = parse_if_match(if_match)
        case = validate.case_write(load_body(), self.limits)
        return self.store.update_case(collection_id, case_id, case, expected)

    def delete_case(self, collection_id: str, case_id: str, if_match: str | None) -> dict:
        self._require_case(collection_id, case_id)
        expected = parse_if_match(if_match)
        return self.store.delete_case(collection_id, case_id, expected)

    def _require_case(self, collection_id: str, case_id: str) -> None:
        collection = self.store.get_collection(collection_id)
        if not any(case["id"] == case_id for case in collection["cases"]):
            raise not_found("case not found")
