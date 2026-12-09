"""Items 6–8: authz on all routes, isolation, Assign09 semantics per account."""

from __future__ import annotations

import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from support import ApiClient, build_app

PASSWORD = "correct horse battery"
VALUE = {"kind": "value", "value": "2"}


class LibraryTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="a10-lib-")
        self.app, self.config, self.db = build_app(Path(self.tmp.name))
        self.client = ApiClient(self.app)
        self.client.register("owner", PASSWORD)
        self.client.login("owner", PASSWORD)

    def tearDown(self):
        self.db.close()
        self.tmp.cleanup()

    def _other(self):
        other = ApiClient(self.app)
        other.register("intruder", PASSWORD)
        other.login("intruder", PASSWORD)
        return other

    # --- item 6 ------------------------------------------------------------

    def test_all_library_routes_require_authentication(self):
        anon = ApiClient(self.app)
        # Seed real ids while authenticated.
        response, body = self.client.json(
            "POST", "/api/v1/programs", {"name": "p", "source": "1"}
        )
        pid = body["program"]["id"]
        response, body = self.client.json("POST", "/api/v1/collections", {"name": "c"})
        cid = body["collection"]["id"]
        etag = response.headers["ETag"]
        response, body = self.client.json(
            "POST", f"/api/v1/collections/{cid}/cases",
            {"name": "t", "source": "1", "expected": VALUE}, etag=etag,
        )
        case_id = body["collection"]["cases"][0]["id"]

        routes = [
            ("GET", "/api/v1/programs", None),
            ("POST", "/api/v1/programs", {"name": "x", "source": "1"}),
            ("GET", f"/api/v1/programs/{pid}", None),
            ("PUT", f"/api/v1/programs/{pid}", {"name": "p", "source": "2"}),
            ("DELETE", f"/api/v1/programs/{pid}", None),
            ("GET", "/api/v1/collections", None),
            ("POST", "/api/v1/collections", {"name": "y"}),
            ("GET", f"/api/v1/collections/{cid}", None),
            ("PUT", f"/api/v1/collections/{cid}", {"name": "c"}),
            ("DELETE", f"/api/v1/collections/{cid}", None),
            ("POST", f"/api/v1/collections/{cid}/cases",
             {"name": "z", "source": "1", "expected": VALUE}),
            ("PUT", f"/api/v1/collections/{cid}/cases/{case_id}",
             {"name": "t", "source": "1", "expected": VALUE}),
            ("DELETE", f"/api/v1/collections/{cid}/cases/{case_id}", None),
        ]
        for method, path, body in routes:
            response = anon.request(
                method, path, body=body, csrf=False, origin=False, etag='"1"'
            )
            self.assertEqual(response.status_code, 401, f"{method} {path}")

    # --- item 7 ------------------------------------------------------------

    def test_cross_account_isolation_and_cursors(self):
        response, body = self.client.json(
            "POST", "/api/v1/programs", {"name": "secret", "source": "1 + 1"}
        )
        pid = body["program"]["id"]
        response, body = self.client.json("POST", "/api/v1/collections", {"name": "c"})
        cid = body["collection"]["id"]
        etag = response.headers["ETag"]
        response, body = self.client.json(
            "POST", f"/api/v1/collections/{cid}/cases",
            {"name": "t", "source": "1", "expected": VALUE}, etag=etag,
        )
        case_id = body["collection"]["cases"][0]["id"]
        cetag = response.headers["ETag"]

        for i in range(3):
            self.client.json("POST", "/api/v1/programs", {"name": f"p{i}", "source": "1"})
        response, body = self.client.json(
            "GET", "/api/v1/programs", query={"limit": "2"}, csrf=False, origin=False
        )
        cursor = body["next_cursor"]

        other = self._other()
        for method, path, payload, etag_value in (
            ("GET", f"/api/v1/programs/{pid}", None, None),
            ("PUT", f"/api/v1/programs/{pid}", {"name": "x", "source": "9"}, '"1"'),
            ("DELETE", f"/api/v1/programs/{pid}", None, '"1"'),
            ("GET", f"/api/v1/collections/{cid}", None, None),
            ("PUT", f"/api/v1/collections/{cid}", {"name": "stolen"}, cetag),
            ("DELETE", f"/api/v1/collections/{cid}", None, cetag),
            ("POST", f"/api/v1/collections/{cid}/cases",
             {"name": "nope", "source": "1", "expected": VALUE}, cetag),
            ("PUT", f"/api/v1/collections/{cid}/cases/{case_id}",
             {"name": "t", "source": "1", "expected": VALUE}, cetag),
            ("DELETE", f"/api/v1/collections/{cid}/cases/{case_id}", None, cetag),
        ):
            response, body = other.json(method, path, payload, etag=etag_value)
            self.assertEqual(response.status_code, 404, f"{method} {path}")

        response, body = other.json("GET", "/api/v1/programs", csrf=False, origin=False)
        self.assertEqual(body["items"], [])
        response, body = other.json(
            "GET", "/api/v1/programs", query={"limit": "2", "cursor": cursor},
            csrf=False, origin=False,
        )
        self.assertEqual(response.status_code, 400)

    # --- item 8 ------------------------------------------------------------

    def test_assign09_semantics_per_account(self):
        response, body = self.client.json(
            "POST", "/api/v1/programs", {"name": "p", "source": "1"}
        )
        pid = body["program"]["id"]
        self.assertEqual(response.headers["ETag"], '"1"')
        response, body = self.client.json(
            "POST", "/api/v1/programs", {"name": "p", "source": "2"}
        )
        self.assertEqual(response.status_code, 409)
        self.assertEqual(body["error"]["code"], "duplicate_name")

        response, body = self.client.json(
            "PUT", f"/api/v1/programs/{pid}",
            {"name": "p", "source": "2"}, etag='"1"',
        )
        self.assertEqual(body["program"]["revision"], 2)
        response, body = self.client.json(
            "PUT", f"/api/v1/programs/{pid}",
            {"name": "p", "source": "3"}, etag='"1"',
        )
        self.assertEqual(response.status_code, 409)
        self.assertEqual(body["error"]["current_revision"], 2)

        response, body = self.client.json("POST", "/api/v1/collections", {"name": "c"})
        cid = body["collection"]["id"]
        etag = response.headers["ETag"]
        for name in ("a", "b", "c"):
            response, body = self.client.json(
                "POST", f"/api/v1/collections/{cid}/cases",
                {"name": name, "source": "1 + 1", "expected": VALUE}, etag=etag,
            )
            etag = response.headers["ETag"]
        names = [c["name"] for c in body["collection"]["cases"]]
        self.assertEqual(names, ["a", "b", "c"])
        middle = body["collection"]["cases"][1]["id"]
        response, body = self.client.json(
            "PUT", f"/api/v1/collections/{cid}/cases/{middle}",
            {"name": "b2", "source": "9", "expected": VALUE}, etag=etag,
        )
        self.assertEqual([c["name"] for c in body["collection"]["cases"]], ["a", "b2", "c"])
        self.assertEqual(body["collection"]["cases"][1]["id"], middle)

        # Program delete does not change case snapshots.
        response, body = self.client.json(
            "POST", "/api/v1/programs", {"name": "src", "source": "1 + 1"}
        )
        self.client.request(
            "DELETE", f"/api/v1/programs/{body['program']['id']}",
            etag=response.headers["ETag"],
        )
        response, body = self.client.json(
            "GET", f"/api/v1/collections/{cid}", csrf=False, origin=False
        )
        self.assertEqual(body["collection"]["cases"][0]["source"], "1 + 1")

    def test_concurrent_updates_and_pagination_snapshot(self):
        response, body = self.client.json(
            "POST", "/api/v1/programs", {"name": "race", "source": "0"}
        )
        pid = body["program"]["id"]
        etag = response.headers["ETag"]

        def attempt(source):
            client = ApiClient(self.app)
            client.login("owner", PASSWORD)
            return client.json(
                "PUT", f"/api/v1/programs/{pid}",
                {"name": "race", "source": source}, etag=etag,
            )

        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(attempt, ["1", "2"]))
        self.assertEqual(sorted(r.status_code for r, _ in results), [200, 409])

        for i in range(3):
            self.client.json("POST", "/api/v1/programs", {"name": f"page{i}", "source": "1"})
        response, first = self.client.json(
            "GET", "/api/v1/programs", query={"limit": "2"}, csrf=False, origin=False
        )
        self.client.json("POST", "/api/v1/programs", {"name": "later", "source": "9"})
        response, second = self.client.json(
            "GET", "/api/v1/programs",
            query={"limit": "2", "cursor": first["next_cursor"]}, csrf=False, origin=False,
        )
        names = {item["name"] for item in second["items"]}
        self.assertNotIn("later", names)


if __name__ == "__main__":
    unittest.main()
