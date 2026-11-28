"""HTTP helpers for the studio database tests."""

from __future__ import annotations

import json
import sys
from pathlib import Path

SOLUTION_DIR = Path(__file__).resolve().parents[1]
if str(SOLUTION_DIR) not in sys.path:
    sys.path.insert(0, str(SOLUTION_DIR))

from studio_db import Limits, create_app  # noqa: E402
from studio_db.service import DatabaseService  # noqa: E402
from studio_db.store import MemoryStore  # noqa: E402


def build_app(limits: Limits | None = None, store: MemoryStore | None = None):
    limits = limits or Limits()
    store = store or MemoryStore(limits)
    return create_app(DatabaseService(store=store, limits=limits), limits=limits)


class ApiClient:
    def __init__(self, app):
        self.http = app.test_client()

    def request(self, method, path, body=None, etag=None, query=None):
        headers = {}
        data = None
        if body is not None:
            headers["Content-Type"] = "application/json"
            data = json.dumps(body)
        if etag is not None:
            headers["If-Match"] = etag
        return self.http.open(
            path,
            method=method,
            data=data,
            headers=headers,
            query_string=query,
        )

    def json(self, method, path, body=None, etag=None, query=None):
        response = self.request(method, path, body=body, etag=etag, query=query)
        payload = response.get_json(silent=True)
        return response, payload
