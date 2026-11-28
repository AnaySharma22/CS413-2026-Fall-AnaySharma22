"""Limits and API version for the in-memory studio database."""

from dataclasses import dataclass

API_VERSION = "1.0"


@dataclass(frozen=True)
class Limits:
    max_body_bytes: int = 1024 * 1024
    max_source_bytes: int = 65_536
    max_name_chars: int = 128
    max_description_chars: int = 1_024
    default_page_size: int = 50
    max_page_size: int = 100
    max_cases_per_collection: int = 100
    max_programs: int = 1_000
    max_collections: int = 1_000
    max_snapshots: int = 1_000
