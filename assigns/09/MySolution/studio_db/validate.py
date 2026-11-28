"""Request-body and query validation for the studio database API."""

from __future__ import annotations

from .config import Limits
from .errors import invalid_request


def require_object(body) -> dict:
    if not isinstance(body, dict):
        raise invalid_request("JSON body must be an object")
    return body


def reject_unknown(body: dict, allowed: set[str]) -> None:
    unknown = set(body) - allowed
    if unknown:
        name = sorted(unknown)[0]
        raise invalid_request(f"unknown field {name!r}")


def trim_name(value, limits: Limits) -> str:
    if not isinstance(value, str):
        raise invalid_request("name must be a nonempty string after trimming")
    name = value.strip()
    if not name:
        raise invalid_request("name must be a nonempty string after trimming")
    if len(name) > limits.max_name_chars:
        raise invalid_request(f"name must be at most {limits.max_name_chars} characters")
    return name


def nonempty_source(value, limits: Limits) -> str:
    if not isinstance(value, str) or value == "":
        raise invalid_request("source must be a nonempty string")
    if len(value.encode("utf-8", "surrogatepass")) > limits.max_source_bytes:
        raise invalid_request(
            f"source must be at most {limits.max_source_bytes} UTF-8 bytes"
        )
    return value


def description_field(body: dict, limits: Limits) -> str:
    if "description" not in body:
        return ""
    value = body["description"]
    if not isinstance(value, str):
        raise invalid_request("description must be a string")
    if len(value) > limits.max_description_chars:
        raise invalid_request(
            f"description must be at most {limits.max_description_chars} characters"
        )
    return value


def expected_field(value) -> dict:
    if not isinstance(value, dict):
        raise invalid_request("expected must be an object")
    reject_unknown(value, {"kind", "value", "category"})
    kind = value.get("kind")
    if kind == "value":
        if set(value) != {"kind", "value"}:
            raise invalid_request("value expectation must contain only kind and value")
        if not isinstance(value.get("value"), str):
            raise invalid_request("expected.value must be a string")
        return {"kind": "value", "value": value["value"]}
    if kind == "error":
        if set(value) != {"kind", "category"}:
            raise invalid_request("error expectation must contain only kind and category")
        category = value.get("category")
        if category not in ("syntax", "type"):
            raise invalid_request("expected.category must be 'syntax' or 'type'")
        return {"kind": "error", "category": category}
    raise invalid_request("expected.kind must be 'value' or 'error'")


def program_write(body, limits: Limits) -> tuple[str, str, str]:
    body = require_object(body)
    reject_unknown(body, {"name", "source", "description"})
    if "name" not in body:
        raise invalid_request("name is required")
    if "source" not in body:
        raise invalid_request("source is required")
    return trim_name(body["name"], limits), nonempty_source(body["source"], limits), description_field(body, limits)


def collection_write(body, limits: Limits) -> tuple[str, str]:
    body = require_object(body)
    reject_unknown(body, {"name", "description"})
    if "name" not in body:
        raise invalid_request("name is required")
    return trim_name(body["name"], limits), description_field(body, limits)


def case_write(body, limits: Limits) -> dict:
    body = require_object(body)
    reject_unknown(body, {"name", "source", "expected", "description"})
    for field in ("name", "source", "expected"):
        if field not in body:
            raise invalid_request(f"{field} is required")
    return {
        "name": trim_name(body["name"], limits),
        "source": nonempty_source(body["source"], limits),
        "expected": expected_field(body["expected"]),
        "description": description_field(body, limits),
    }


def page_args(args, limits: Limits) -> tuple[int, str | None]:
    unknown = sorted(set(args) - {"limit", "cursor"})
    if unknown:
        raise invalid_request(f"unknown query parameter {unknown[0]!r}")
    raw_limit = args.get("limit")
    if raw_limit is None:
        limit = limits.default_page_size
    else:
        try:
            limit = int(raw_limit)
        except (TypeError, ValueError) as error:
            raise invalid_request("limit must be an integer") from error
        if isinstance(raw_limit, str) and raw_limit.strip() != str(limit):
            raise invalid_request("limit must be an integer")
        if limit < 1 or limit > limits.max_page_size:
            raise invalid_request(
                f"limit must be between 1 and {limits.max_page_size}"
            )
    cursor = args.get("cursor")
    if cursor is not None and not isinstance(cursor, str):
        raise invalid_request("cursor must be a string")
    if cursor == "":
        raise invalid_request("cursor must be a nonempty string when provided")
    return limit, cursor
