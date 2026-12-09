"""schema/openapi.yaml matches the implementation: same routes, and real responses validate."""

from __future__ import annotations

import re
import tempfile
import unittest
from pathlib import Path

import yaml
from jsonschema import Draft202012Validator

from support import SOLUTION_DIR, ApiClient, build_app

DOC = yaml.safe_load((SOLUTION_DIR / "schema" / "openapi.yaml").read_text(encoding="utf-8"))
PREFIX = "/api/v1"
PASSWORD = "correct horse battery"
VALUE_2 = {"kind": "value", "value": "2"}


def resolve(node: dict) -> dict:
    while "$ref" in node:
        target = DOC
        for part in node["$ref"].removeprefix("#/").split("/"):
            target = target[part]
        node = target
    return node


def openapi_path(rule: str) -> str:
    path = rule.removeprefix(PREFIX)
    path = re.sub(r"<(program_id|collection_id)>", "{id}", path)
    return re.sub(r"<case_id>", "{case_id}", path)


class ContractTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="a10-contract-")
        self.app, self.config, self.db = build_app(
            Path(self.tmp.name), auth_max_failures=2, auth_base_delay_seconds=5
        )
        self.client = ApiClient(self.app)
        self.checked: set[tuple[str, str, int]] = set()

    def tearDown(self):
        self.db.close()
        self.tmp.cleanup()

    def check(self, template: str, method: str, response):
        operation = DOC["paths"][template][method.lower()]
        status = str(response.status_code)
        self.assertIn(status, operation["responses"],
                      f"{method} {template} returned undocumented {status}")
        spec = resolve(operation["responses"][status])
        content = spec.get("content")
        if content is None:
            self.assertEqual(response.data, b"")
        else:
            self.assertEqual(response.mimetype, "application/json")
            schema = {**content["application/json"]["schema"], "components": DOC["components"]}
            Draft202012Validator(schema).validate(response.get_json())
        if "ETag" in spec.get("headers", {}):
            self.assertRegex(response.headers.get("ETag", ""), r'^"[0-9]+"$')
        self.checked.add((template, method, response.status_code))
        return response.get_json()

    def call(self, template, method, path, body=None, etag=None, query=None, csrf=True):
        response = self.client.request(method, PREFIX + path, body=body, etag=etag,
                                       query=query, csrf=csrf)
        return response, self.check(template, method, response)

    def test_every_flask_route_is_documented_and_vice_versa(self):
        implemented = set()
        for rule in self.app.url_map.iter_rules():
            if not rule.rule.startswith(PREFIX):
                continue
            for method in rule.methods - {"HEAD", "OPTIONS"}:
                implemented.add((openapi_path(rule.rule), method.lower()))
        documented = {(path, method) for path, item in DOC["paths"].items()
                      for method in item if method in {"get", "post", "put", "delete"}}
        self.assertEqual(implemented, documented)

    def test_auth_responses_validate_against_openapi(self):
        call = self.call
        call("/health", "GET", "/health")
        call("/client-config", "GET", "/client-config")
        call("/auth/me", "GET", "/auth/me")
        call("/programs", "GET", "/programs")
        self.client.refresh_csrf()
        call("/auth/csrf", "GET", "/auth/csrf")
        call("/auth/register", "POST", "/auth/register", {"username": "ab", "password": PASSWORD})
        call("/auth/register", "POST", "/auth/register", {"username": "alice", "password": PASSWORD})
        call("/auth/register", "POST", "/auth/register", {"username": "x"}, csrf=False)
        call("/auth/login", "POST", "/auth/login", {"username": "alice", "password": "nope-nope-nope!"})
        call("/auth/login", "POST", "/auth/login", {"username": "alice", "password": "nope-nope-nope!"})
        call("/auth/login", "POST", "/auth/login", {"username": "alice", "password": PASSWORD})
        self.db.execute("DELETE FROM auth_attempts")
        self.client.refresh_csrf()
        response, body = call("/auth/login", "POST", "/auth/login",
                              {"username": "alice", "password": PASSWORD})
        self.client.csrf = body["csrf_token"]
        call("/auth/me", "GET", "/auth/me")
        call("/auth/csrf", "GET", "/auth/csrf")
        call("/auth/password", "PUT", "/auth/password",
             {"current_password": PASSWORD, "new_password": "short"})
        response, body = call("/auth/password", "PUT", "/auth/password",
                              {"current_password": PASSWORD, "new_password": "a new long passphrase"})
        self.client.csrf = body["csrf_token"]
        call("/auth/logout", "POST", "/auth/logout", {}, csrf=False)
        call("/auth/logout", "POST", "/auth/logout", {})
        call("/auth/logout", "POST", "/auth/logout", {})

        statuses = {status for _, _, status in self.checked}
        self.assertTrue({200, 400, 401, 403, 429} <= statuses, statuses)

    def test_library_responses_validate_against_openapi(self):
        self.client.register("libuser", PASSWORD)
        self.client.login("libuser", PASSWORD)
        call = self.call

        r, body = call("/programs", "POST", "/programs", {"name": "p", "source": "1", "description": "d"})
        pid, petag = body["program"]["id"], r.headers["ETag"]
        call("/programs", "POST", "/programs", {"name": "p", "source": "1"})
        call("/programs", "POST", "/programs", {"name": "", "source": "1"})
        call("/programs", "POST", "/programs", {"name": "q", "source": "2"}, csrf=False)
        call("/programs", "POST", "/programs", {"name": "q", "source": "2"})
        call("/programs", "GET", "/programs", query={"limit": "1"})
        call("/programs", "GET", "/programs", query={"limit": "0"})
        call("/programs/{id}", "GET", f"/programs/{pid}")
        call("/programs/{id}", "GET", "/programs/missing")
        call("/programs/{id}", "PUT", f"/programs/{pid}", {"name": "p", "source": "2"})
        r, _ = call("/programs/{id}", "PUT", f"/programs/{pid}", {"name": "p", "source": "2"}, etag=petag)
        call("/programs/{id}", "PUT", f"/programs/{pid}", {"name": "p", "source": "3"}, etag=petag)
        call("/programs/{id}", "DELETE", f"/programs/{pid}", etag='"x"')
        call("/programs/{id}", "DELETE", f"/programs/{pid}", etag=r.headers["ETag"])

        r, body = call("/collections", "POST", "/collections", {"name": "c"})
        cid, cetag = body["collection"]["id"], r.headers["ETag"]
        call("/collections", "GET", "/collections")
        call("/collections/{id}", "GET", f"/collections/{cid}")
        r, _ = call("/collections/{id}", "PUT", f"/collections/{cid}", {"name": "c2"}, etag=cetag)
        cetag = r.headers["ETag"]
        cases = f"/collections/{cid}/cases"
        r, body = call("/collections/{id}/cases", "POST", cases,
                       {"name": "a", "source": "1", "expected": VALUE_2}, etag=cetag)
        cetag, case_id = r.headers["ETag"], body["collection"]["cases"][0]["id"]
        call("/collections/{id}/cases", "POST", cases,
             {"name": "b", "source": "if then", "expected": {"kind": "error", "category": "syntax"}})
        call("/collections/{id}/cases", "POST", cases,
             {"name": "a", "source": "1", "expected": VALUE_2}, etag=cetag)
        one = f"{cases}/{case_id}"
        r, _ = call("/collections/{id}/cases/{case_id}", "PUT", one,
                    {"name": "a", "source": "1 + true", "expected": {"kind": "error", "category": "type"}},
                    etag=cetag)
        cetag = r.headers["ETag"]
        call("/collections/{id}/cases/{case_id}", "PUT", f"{cases}/missing",
             {"name": "a", "source": "1", "expected": VALUE_2}, etag=cetag)
        r, _ = call("/collections/{id}/cases/{case_id}", "DELETE", one, etag=cetag)
        call("/collections/{id}", "DELETE", f"/collections/{cid}", etag=r.headers["ETag"])

        response = self.client.http.post(
            PREFIX + "/programs", data="x", content_type="text/plain",
            headers={"Origin": self.client.origin, "X-CSRF-Token": self.client.csrf},
        )
        self.check("/programs", "POST", response)
        response = self.app.test_client().post(PREFIX + "/health")
        self.assertEqual(response.status_code, 405)
        Draft202012Validator({"$ref": "#/components/schemas/ErrorBody",
                              "components": DOC["components"]}).validate(response.get_json())

        statuses = {status for _, _, status in self.checked}
        self.assertTrue({200, 201, 204, 400, 403, 404, 409, 415, 428} <= statuses, statuses)


if __name__ == "__main__":
    unittest.main()
