"""HTTP helpers for Assign10 tests."""

from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path

SOLUTION_DIR = Path(__file__).resolve().parents[1]
if str(SOLUTION_DIR) not in sys.path:
    sys.path.insert(0, str(SOLUTION_DIR))

from studio_db import AppConfig, create_app  # noqa: E402
from studio_db.db import Database  # noqa: E402


def build_app(tmp_path: Path | None = None, **config_overrides):
    root = Path(tmp_path) if tmp_path else Path(tempfile.mkdtemp(prefix="studio10-"))
    settings = {
        "data_dir": root,
        "database_path": root / "studio.db",
        "backup_dir": root / "backups",
        "app_origin": "http://127.0.0.1:8001",
        "allowed_origins": frozenset({"http://127.0.0.1:8001", "http://localhost:8001"}),
        "secure_cookies": False,
    }
    settings.update({k: v for k, v in config_overrides.items() if k != "limits"})
    config = AppConfig(**settings)
    if "limits" in config_overrides:
        config.limits = config_overrides["limits"]
    db = Database(config.database_path)
    app = create_app(config=config, database=db)
    app.config["TESTING"] = True
    return app, config, db


class ApiClient:
    def __init__(self, app, origin: str = "http://127.0.0.1:8001"):
        self.http = app.test_client()
        self.origin = origin
        self.csrf = None

    def request(self, method, path, body=None, etag=None, query=None, csrf=True, origin=True):
        headers = {}
        data = None
        if body is not None:
            headers["Content-Type"] = "application/json"
            data = json.dumps(body)
        if etag is not None:
            headers["If-Match"] = etag
        if origin:
            headers["Origin"] = self.origin
        if csrf and method.upper() in {"POST", "PUT", "PATCH", "DELETE"}:
            if self.csrf is None:
                self.refresh_csrf()
            headers["X-CSRF-Token"] = self.csrf
        return self.http.open(
            path, method=method, data=data, headers=headers, query_string=query
        )

    def json(self, method, path, body=None, etag=None, query=None, csrf=True, origin=True):
        response = self.request(method, path, body=body, etag=etag, query=query,
                                csrf=csrf, origin=origin)
        return response, response.get_json(silent=True)

    def refresh_csrf(self):
        response = self.http.get(
            "/api/v1/auth/csrf",
            headers={"Origin": self.origin, "Sec-Fetch-Site": "same-origin"},
        )
        payload = response.get_json()
        self.csrf = payload["csrf_token"]
        return self.csrf

    def register(self, username, password):
        self.refresh_csrf()
        return self.json("POST", "/api/v1/auth/register",
                         {"username": username, "password": password})

    def login(self, username, password):
        self.refresh_csrf()
        response, body = self.json(
            "POST", "/api/v1/auth/login",
            {"username": username, "password": password},
        )
        if response.status_code == 200 and body.get("csrf_token"):
            self.csrf = body["csrf_token"]
        return response, body
