"""REST API tests through Flask's HTTP test client, grouped by the brief's items 1-8."""

from __future__ import annotations

import threading
import unittest

from support import ApiClient, Limits, MemoryStore, build_app

VALUE_2 = {"kind": "value", "value": "2"}


class ApiTestCase(unittest.TestCase):
    limits = Limits()

    def setUp(self):
        self.store = MemoryStore(self.limits)
        self.app = build_app(limits=self.limits, store=self.store)
        self.client = ApiClient(self.app)
        self.raw = self.app.test_client()

    def create_program(self, name="p1", source="1 + 1", description=None):
        body = {"name": name, "source": source}
        if description is not None:
            body["description"] = description
        response, payload = self.client.json("POST", "/api/v1/programs", body)
        self.assertEqual(response.status_code, 201, payload)
        return payload["program"], response.headers["ETag"]

    def create_collection(self, name="c1", description=None):
        body = {"name": name}
        if description is not None:
            body["description"] = description
        response, payload = self.client.json("POST", "/api/v1/collections", body)
        self.assertEqual(response.status_code, 201, payload)
        return payload["collection"], response.headers["ETag"]

    def add_case(self, collection_id, etag, name, source="1 + 1", expected=VALUE_2, **extra):
        body = {"name": name, "source": source, "expected": expected, **extra}
        return self.client.json(
            "POST", f"/api/v1/collections/{collection_id}/cases", body, etag=etag
        )

    def assertError(self, response, payload, status, code):
        self.assertEqual(response.status_code, status, payload)
        self.assertEqual(response.mimetype, "application/json")
        self.assertEqual(payload["error"]["code"], code)
        self.assertIsInstance(payload["error"]["message"], str)


class T1HealthAndTransport(ApiTestCase):
    def test_health(self):
        response, body = self.client.json("GET", "/api/v1/health")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.mimetype, "application/json")
        self.assertEqual(body, {"status": "ok", "version": "1.0"})

    def test_wrong_content_type_is_415(self):
        for content_type in ("text/plain", "application/x-www-form-urlencoded",
                             "application/json; charset=latin-1"):
            response = self.raw.post("/api/v1/programs", data='{"name":"a","source":"1"}',
                                     content_type=content_type)
            self.assertError(response, response.get_json(), 415, "invalid_request")
        response = self.raw.post("/api/v1/programs", data='{"name":"a","source":"1"}')
        self.assertError(response, response.get_json(), 415, "invalid_request")

    def test_json_with_utf8_charset_is_accepted(self):
        response = self.raw.post("/api/v1/programs", data='{"name":"a","source":"1"}',
                                 content_type="application/json; charset=utf-8")
        self.assertEqual(response.status_code, 201)

    def test_malformed_or_empty_json_is_400(self):
        for data in ("{", "", "nul", b"\xff\xfe"):
            response = self.raw.post("/api/v1/programs", data=data, content_type="application/json")
            self.assertError(response, response.get_json(), 400, "invalid_request")

    def test_body_must_be_an_object(self):
        for data in ("[]", '"x"', "3", "null"):
            response = self.raw.post("/api/v1/programs", data=data, content_type="application/json")
            self.assertError(response, response.get_json(), 400, "invalid_request")

    def test_unknown_route_is_404_json(self):
        for path in ("/api/v1/nope", "/api/v2/programs", "/api/v1/programs/x/extra"):
            response = self.raw.get(path)
            self.assertError(response, response.get_json(), 404, "record_not_found")

    def test_unsupported_method_is_405_with_allow(self):
        cases = [
            ("PATCH", "/api/v1/programs/x"),
            ("DELETE", "/api/v1/programs"),
            ("PUT", "/api/v1/collections"),
            ("POST", "/api/v1/health"),
            ("GET", "/api/v1/collections/x/cases"),
        ]
        for method, path in cases:
            response = self.raw.open(path, method=method)
            self.assertError(response, response.get_json(), 405, "invalid_request")
            self.assertTrue(response.headers.get("Allow"))

    def test_oversized_body_is_413(self):
        response = self.raw.post("/api/v1/programs", data="x" * (self.limits.max_body_bytes + 1),
                                 content_type="application/json")
        self.assertError(response, response.get_json(), 413, "invalid_request")

    def test_unexpected_failure_is_500_without_details(self):
        def boom(*_args, **_kwargs):
            raise RuntimeError("secret path C:\\internal\\store.py")

        self.store.create_program = boom
        self.app.logger.disabled = True
        response, payload = self.client.json("POST", "/api/v1/programs", {"name": "a", "source": "1"})
        self.assertError(response, payload, 500, "internal_error")
        self.assertNotIn("secret", response.get_data(as_text=True))
        self.assertNotIn("Traceback", response.get_data(as_text=True))

    def test_studio_page_is_served(self):
        with self.raw.get("/") as response:
            self.assertEqual(response.status_code, 200)
            self.assertIn(b"cleared when the service process stops", response.data)
        for name in ("storage.js", "app.js", "app.css"):
            with self.raw.get(f"/static/{name}") as response:
                self.assertEqual(response.status_code, 200)


class T2ProgramAndCollectionCrud(ApiTestCase):
    def test_program_create_get_update_delete(self):
        program, etag = self.create_program("fact", "1 + 2", "d")
        self.assertEqual(etag, '"1"')
        self.assertEqual(set(program), {"id", "name", "source", "description",
                                        "created_at", "updated_at", "revision"})
        self.assertEqual((program["name"], program["source"], program["description"],
                          program["revision"]), ("fact", "1 + 2", "d", 1))
        self.assertTrue(program["created_at"].endswith("Z"))
        self.assertEqual(program["created_at"], program["updated_at"])

        response, body = self.client.json("GET", f"/api/v1/programs/{program['id']}")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.headers["ETag"], '"1"')
        self.assertEqual(body, {"program": program})

        response, body = self.client.json(
            "PUT", f"/api/v1/programs/{program['id']}",
            {"name": "fact", "source": "2 + 2"}, etag=etag,
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.headers["ETag"], '"2"')
        updated = body["program"]
        self.assertEqual((updated["revision"], updated["source"], updated["description"]),
                         (2, "2 + 2", ""))
        self.assertEqual(updated["created_at"], program["created_at"])
        self.assertGreaterEqual(updated["updated_at"], program["updated_at"])

        response = self.client.request("DELETE", f"/api/v1/programs/{program['id']}", etag='"2"')
        self.assertEqual(response.status_code, 204)
        self.assertEqual(response.data, b"")
        response, body = self.client.json("GET", f"/api/v1/programs/{program['id']}")
        self.assertError(response, body, 404, "record_not_found")

    def test_description_defaults_to_empty(self):
        program, _ = self.create_program("nodesc", "1")
        self.assertEqual(program["description"], "")
        collection, _ = self.create_collection("nodesc")
        self.assertEqual(collection["description"], "")

    def test_list_programs_returns_full_records_in_creation_order(self):
        names = [f"p{i}" for i in range(5)]
        for name in names:
            self.create_program(name, "1")
        _, body = self.client.json("GET", "/api/v1/programs")
        first = body["items"][0]
        self.assertEqual([item["name"] for item in body["items"]], names)
        self.assertIsNone(body["next_cursor"])
        self.assertEqual(set(first), {"id", "name", "source", "description",
                                      "created_at", "updated_at", "revision"})
        self.client.json("PUT", f"/api/v1/programs/{first['id']}",
                         {"name": "p0", "source": "9"}, etag='"1"')
        _, body = self.client.json("GET", "/api/v1/programs")
        self.assertEqual([item["name"] for item in body["items"]], names)

    def test_collection_create_list_get_update_delete(self):
        collection, etag = self.create_collection("suite", "about")
        self.assertEqual(set(collection), {"id", "name", "description", "created_at",
                                           "updated_at", "revision", "cases"})
        self.assertEqual((collection["revision"], collection["cases"]), (1, []))

        _, body = self.client.json("GET", "/api/v1/collections")
        self.assertEqual(body["items"], [collection])
        self.assertIsNone(body["next_cursor"])

        response, body = self.client.json("GET", f"/api/v1/collections/{collection['id']}")
        self.assertEqual(response.headers["ETag"], '"1"')
        self.assertEqual(body, {"collection": collection})

        response, body = self.client.json(
            "PUT", f"/api/v1/collections/{collection['id']}",
            {"name": "suite2", "description": "x"}, etag=etag,
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.headers["ETag"], '"2"')
        self.assertEqual((body["collection"]["name"], body["collection"]["revision"]), ("suite2", 2))

        response = self.client.request("DELETE", f"/api/v1/collections/{collection['id']}", etag='"2"')
        self.assertEqual(response.status_code, 204)
        response, body = self.client.json("GET", f"/api/v1/collections/{collection['id']}")
        self.assertError(response, body, 404, "record_not_found")

    def test_collection_metadata_update_leaves_cases_and_order(self):
        collection, etag = self.create_collection("meta")
        for name in ("a", "b", "c"):
            response, body = self.add_case(collection["id"], etag, name)
            etag = response.headers["ETag"]
        before = body["collection"]["cases"]
        response, body = self.client.json(
            "PUT", f"/api/v1/collections/{collection['id']}",
            {"name": "meta2", "description": "x"}, etag=etag,
        )
        self.assertEqual(body["collection"]["cases"], before)

    def test_collection_list_entries_include_cases(self):
        collection, etag = self.create_collection("with")
        self.add_case(collection["id"], etag, "only")
        _, body = self.client.json("GET", "/api/v1/collections")
        self.assertEqual([case["name"] for case in body["items"][0]["cases"]], ["only"])


class T3TestCases(ApiTestCase):
    def test_add_update_delete_and_order(self):
        collection, etag = self.create_collection("suite")
        for name, value in (("a", "1"), ("b", "2"), ("c", "3")):
            response, body = self.add_case(collection["id"], etag, name, value,
                                           {"kind": "value", "value": value})
            self.assertEqual(response.status_code, 201)
            self.assertEqual(response.headers["ETag"], f'"{body["collection"]["revision"]}"')
            etag = response.headers["ETag"]
        cases = body["collection"]["cases"]
        self.assertEqual([case["name"] for case in cases], ["a", "b", "c"])
        self.assertEqual(set(cases[0]), {"id", "name", "source", "expected", "description"})
        self.assertEqual(len({case["id"] for case in cases}), 3)

        middle = cases[1]
        response, body = self.client.json(
            "PUT", f"/api/v1/collections/{collection['id']}/cases/{middle['id']}",
            {"name": "b2", "source": "if then", "expected": {"kind": "error", "category": "syntax"},
             "description": "now an error case"},
            etag=etag,
        )
        self.assertEqual(response.status_code, 200)
        updated = body["collection"]["cases"]
        self.assertEqual([case["name"] for case in updated], ["a", "b2", "c"])
        self.assertEqual(updated[1]["id"], middle["id"])
        self.assertEqual(updated[1]["expected"], {"kind": "error", "category": "syntax"})
        etag = response.headers["ETag"]

        response, body = self.client.json(
            "DELETE", f"/api/v1/collections/{collection['id']}/cases/{middle['id']}", etag=etag
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.headers["ETag"], '"6"')
        self.assertEqual([case["name"] for case in body["collection"]["cases"]], ["a", "c"])

        response, body = self.client.json("GET", f"/api/v1/collections/{collection['id']}")
        self.assertEqual([case["name"] for case in body["collection"]["cases"]], ["a", "c"])
        self.assertEqual(body["collection"]["revision"], 6)

    def test_all_three_expected_shapes_round_trip(self):
        collection, etag = self.create_collection("shapes")
        shapes = [{"kind": "value", "value": "720"}, {"kind": "error", "category": "syntax"},
                  {"kind": "error", "category": "type"}]
        for index, expected in enumerate(shapes):
            response, body = self.add_case(collection["id"], etag, f"c{index}", "x", expected)
            etag = response.headers["ETag"]
        self.assertEqual([case["expected"] for case in body["collection"]["cases"]], shapes)

    def test_case_ids_are_server_generated(self):
        collection, etag = self.create_collection("ids")
        response, body = self.add_case(collection["id"], etag, "x", id="mine")
        self.assertError(response, body, 400, "invalid_request")


class T4Validation(ApiTestCase):
    def post(self, path, body):
        return self.client.json("POST", path, body)

    def test_missing_fields(self):
        for body in ({"source": "1"}, {"name": "a"}, {}):
            self.assertError(*self.post("/api/v1/programs", body), 400, "invalid_request")
        self.assertError(*self.post("/api/v1/collections", {"description": "x"}), 400, "invalid_request")
        collection, etag = self.create_collection()
        path = f"/api/v1/collections/{collection['id']}/cases"
        for body in ({"source": "1", "expected": VALUE_2}, {"name": "a", "expected": VALUE_2},
                     {"name": "a", "source": "1"}):
            response, payload = self.client.json("POST", path, body, etag=etag)
            self.assertError(response, payload, 400, "invalid_request")

    def test_wrongly_typed_fields(self):
        bodies = [
            {"name": 1, "source": "1"},
            {"name": "a", "source": 1},
            {"name": "a", "source": "1", "description": 5},
            {"name": ["a"], "source": "1"},
            {"name": "a", "source": None},
        ]
        for body in bodies:
            self.assertError(*self.post("/api/v1/programs", body), 400, "invalid_request")
        collection, etag = self.create_collection()
        for expected in ("2", {"kind": "value", "value": 2}, {"kind": "error", "category": 1}, None):
            response, payload = self.add_case(collection["id"], etag, "a", expected=expected)
            self.assertError(response, payload, 400, "invalid_request")

    def test_blank_names_and_empty_source(self):
        for body in ({"name": "", "source": "1"}, {"name": "   ", "source": "1"},
                     {"name": "a", "source": ""}):
            self.assertError(*self.post("/api/v1/programs", body), 400, "invalid_request")
        self.assertError(*self.post("/api/v1/collections", {"name": "\t"}), 400, "invalid_request")

    def test_names_are_trimmed(self):
        program, _ = self.create_program("  spaced  ", "1")
        self.assertEqual(program["name"], "spaced")

    def test_oversized_fields(self):
        limits = self.limits
        too_long = [
            {"name": "n" * (limits.max_name_chars + 1), "source": "1"},
            {"name": "a", "source": "x" * (limits.max_source_bytes + 1)},
            {"name": "a", "source": "é" * (limits.max_source_bytes // 2 + 1)},
            {"name": "a", "source": "1", "description": "d" * (limits.max_description_chars + 1)},
        ]
        for body in too_long:
            response, payload = self.post("/api/v1/programs", body)
            self.assertError(response, payload, 400, "invalid_request")
            self.assertIn("at most", payload["error"]["message"])
        at_limit = {"name": "n" * limits.max_name_chars, "source": "x" * limits.max_source_bytes,
                    "description": "d" * limits.max_description_chars}
        self.assertEqual(self.post("/api/v1/programs", at_limit)[0].status_code, 201)

    def test_unknown_fields(self):
        for body in ({"name": "a", "source": "1", "extra": 1},
                     {"name": "a", "source": "1", "id": "x"},
                     {"name": "a", "source": "1", "revision": 1}):
            self.assertError(*self.post("/api/v1/programs", body), 400, "invalid_request")
        self.assertError(*self.post("/api/v1/collections", {"name": "a", "cases": []}),
                         400, "invalid_request")
        collection, etag = self.create_collection()
        for expected in ({"kind": "value", "value": "1", "category": "type"},
                         {"kind": "error", "category": "type", "value": "1"},
                         {"kind": "value", "value": "1", "x": 1},
                         {"kind": "error", "category": "runtime"},
                         {"kind": "other"}):
            response, payload = self.add_case(collection["id"], etag, "a", expected=expected)
            self.assertError(response, payload, 400, "invalid_request")

    def test_invalid_query_parameters(self):
        for query in ({"limit": "0"}, {"limit": "101"}, {"limit": "abc"}, {"limit": "1.5"},
                      {"limit": "-1"}, {"cursor": ""}, {"cursor": "not-a-cursor"}, {"page": "2"}):
            response, payload = self.client.json("GET", "/api/v1/programs", query=query)
            self.assertError(response, payload, 400, "invalid_request")

    def test_capacity_limits(self):
        tiny = Limits(max_programs=1, max_collections=1, max_cases_per_collection=1)
        client = ApiClient(build_app(limits=tiny, store=MemoryStore(tiny)))
        client.json("POST", "/api/v1/programs", {"name": "one", "source": "1"})
        self.assertError(*client.json("POST", "/api/v1/programs", {"name": "two", "source": "2"}),
                         409, "capacity_limit")
        response, body = client.json("POST", "/api/v1/collections", {"name": "c"})
        self.assertError(*client.json("POST", "/api/v1/collections", {"name": "d"}),
                         409, "capacity_limit")
        path = f"/api/v1/collections/{body['collection']['id']}/cases"
        response, body = client.json("POST", path, {"name": "a", "source": "1", "expected": VALUE_2},
                                     etag=response.headers["ETag"])
        response, body = client.json("POST", path, {"name": "b", "source": "1", "expected": VALUE_2},
                                     etag=response.headers["ETag"])
        self.assertError(response, body, 409, "capacity_limit")


class T5NamesIdsAndPages(ApiTestCase):
    def test_duplicate_names_after_trimming(self):
        self.create_program("same", "1")
        self.assertError(*self.client.json("POST", "/api/v1/programs", {"name": " same ", "source": "2"}),
                         409, "duplicate_name")
        collection, etag = self.create_collection("same")
        response, body = self.add_case(collection["id"], etag, "same")
        etag = response.headers["ETag"]
        self.assertError(*self.add_case(collection["id"], etag, "same  "), 409, "duplicate_name")
        other, other_etag = self.create_collection("other")
        self.assertEqual(self.add_case(other["id"], other_etag, "same")[0].status_code, 201)

    def test_duplicate_name_on_update_is_rejected_and_unchanged(self):
        first, _ = self.create_program("first", "1")
        second, etag = self.create_program("second", "2")
        response, body = self.client.json("PUT", f"/api/v1/programs/{second['id']}",
                                          {"name": "first", "source": "2"}, etag=etag)
        self.assertError(response, body, 409, "duplicate_name")
        _, body = self.client.json("GET", f"/api/v1/programs/{second['id']}")
        self.assertEqual((body["program"]["name"], body["program"]["revision"]), ("second", 1))
        response, _ = self.client.json("PUT", f"/api/v1/programs/{second['id']}",
                                       {"name": " second ", "source": "3"}, etag=etag)
        self.assertEqual(response.status_code, 200)

        c1, _ = self.create_collection("c1")
        c2, etag = self.create_collection("c2")
        self.assertError(*self.client.json("PUT", f"/api/v1/collections/{c2['id']}",
                                           {"name": "c1"}, etag=etag), 409, "duplicate_name")

    def test_unknown_ids_are_404_even_without_if_match(self):
        body = {"name": "x", "source": "1"}
        for method, path, payload in (
            ("GET", "/api/v1/programs/missing", None),
            ("PUT", "/api/v1/programs/missing", body),
            ("DELETE", "/api/v1/programs/missing", None),
            ("GET", "/api/v1/collections/missing", None),
            ("PUT", "/api/v1/collections/missing", {"name": "x"}),
            ("DELETE", "/api/v1/collections/missing", None),
            ("POST", "/api/v1/collections/missing/cases", {"name": "x", "source": "1", "expected": VALUE_2}),
        ):
            for etag in (None, '"99"'):
                self.assertError(*self.client.json(method, path, payload, etag=etag), 404, "record_not_found")

    def test_unknown_case_id_is_404_before_428_or_409(self):
        collection, etag = self.create_collection()
        path = f"/api/v1/collections/{collection['id']}/cases/missing"
        case = {"name": "x", "source": "1", "expected": VALUE_2}
        for etag_value in (None, '"99"', etag):
            self.assertError(*self.client.json("PUT", path, case, etag=etag_value), 404, "record_not_found")
            self.assertError(*self.client.json("DELETE", path, etag=etag_value), 404, "record_not_found")
        _, body = self.client.json("GET", f"/api/v1/collections/{collection['id']}")
        self.assertEqual(body["collection"]["revision"], 1)

    def test_page_boundaries(self):
        for index in range(5):
            self.create_program(f"p{index}", str(index))
        seen = []
        cursor = None
        pages = 0
        while True:
            query = {"limit": "2"} if cursor is None else {"limit": "2", "cursor": cursor}
            response, body = self.client.json("GET", "/api/v1/programs", query=query)
            self.assertEqual(response.status_code, 200)
            self.assertLessEqual(len(body["items"]), 2)
            seen += [item["name"] for item in body["items"]]
            pages += 1
            cursor = body["next_cursor"]
            if cursor is None:
                break
        self.assertEqual((seen, pages), ([f"p{i}" for i in range(5)], 3))

        _, body = self.client.json("GET", "/api/v1/programs", query={"limit": "5"})
        self.assertEqual((len(body["items"]), body["next_cursor"]), (5, None))
        _, body = self.client.json("GET", "/api/v1/programs", query={"limit": "1"})
        self.assertEqual(len(body["items"]), 1)
        self.assertIsNotNone(body["next_cursor"])
        _, body = self.client.json("GET", "/api/v1/collections")
        self.assertEqual(body, {"items": [], "next_cursor": None})

    def test_cursor_is_bound_to_its_resource(self):
        for index in range(3):
            self.create_program(f"p{index}", "1")
        _, body = self.client.json("GET", "/api/v1/programs", query={"limit": "1"})
        response, payload = self.client.json("GET", "/api/v1/collections",
                                             query={"cursor": body["next_cursor"]})
        self.assertError(response, payload, 400, "invalid_request")

    def test_snapshot_keeps_captured_records(self):
        programs = [self.create_program(f"p{i}", str(i)) for i in range(4)]
        _, first = self.client.json("GET", "/api/v1/programs", query={"limit": "2"})
        self.create_program("later", "9")
        (p2, etag2), (p3, etag3) = programs[2], programs[3]
        self.client.json("PUT", f"/api/v1/programs/{p2['id']}", {"name": "renamed", "source": "x"}, etag=etag2)
        self.client.request("DELETE", f"/api/v1/programs/{p3['id']}", etag=etag3)

        _, second = self.client.json("GET", "/api/v1/programs",
                                     query={"limit": "2", "cursor": first["next_cursor"]})
        self.assertEqual(second["items"], [p2, p3])
        self.assertIsNone(second["next_cursor"])
        _, again = self.client.json("GET", "/api/v1/programs",
                                    query={"limit": "2", "cursor": first["next_cursor"]})
        self.assertEqual(again["items"], second["items"])

        _, fresh = self.client.json("GET", "/api/v1/programs")
        self.assertEqual([item["name"] for item in fresh["items"]], ["p0", "p1", "renamed", "later"])

    def test_snapshot_limit_expires_oldest_cursor(self):
        tiny = Limits(max_snapshots=2)
        client = ApiClient(build_app(limits=tiny, store=MemoryStore(tiny)))
        for index in range(3):
            client.json("POST", "/api/v1/programs", {"name": f"p{index}", "source": "1"})
        cursors = [client.json("GET", "/api/v1/programs", query={"limit": "1"})[1]["next_cursor"]
                   for _ in range(3)]
        response, body = client.json("GET", "/api/v1/programs", query={"cursor": cursors[0]})
        self.assertError(response, body, 400, "invalid_request")
        self.assertEqual(client.json("GET", "/api/v1/programs", query={"cursor": cursors[2]})[0].status_code, 200)


class T6RevisionsAndNoPartialMutation(ApiTestCase):
    def test_each_update_increments_by_one(self):
        program, etag = self.create_program("rev", "1")
        for expected_revision in (2, 3, 4):
            response, body = self.client.json("PUT", f"/api/v1/programs/{program['id']}",
                                              {"name": "rev", "source": str(expected_revision)}, etag=etag)
            etag = response.headers["ETag"]
            self.assertEqual((body["program"]["revision"], etag),
                             (expected_revision, f'"{expected_revision}"'))

    def test_stale_update_conflicts_and_leaves_record(self):
        program, etag = self.create_program("rev", "1")
        self.client.json("PUT", f"/api/v1/programs/{program['id']}", {"name": "rev", "source": "2"}, etag=etag)
        response, body = self.client.json("PUT", f"/api/v1/programs/{program['id']}",
                                          {"name": "other", "source": "9"}, etag=etag)
        self.assertError(response, body, 409, "revision_conflict")
        self.assertEqual(body["error"]["current_revision"], 2)
        response, body = self.client.json("GET", f"/api/v1/programs/{program['id']}")
        self.assertEqual((body["program"]["name"], body["program"]["source"], body["program"]["revision"]),
                         ("rev", "2", 2))
        self.assertEqual(response.headers["ETag"], '"2"')

    def test_stale_delete_conflicts_and_keeps_record(self):
        program, _ = self.create_program("keep", "1")
        response, body = self.client.json("DELETE", f"/api/v1/programs/{program['id']}", etag='"7"')
        self.assertError(response, body, 409, "revision_conflict")
        self.assertEqual(body["error"]["current_revision"], 1)
        self.assertEqual(self.client.json("GET", f"/api/v1/programs/{program['id']}")[0].status_code, 200)
        collection, _ = self.create_collection("keep")
        response, body = self.client.json("DELETE", f"/api/v1/collections/{collection['id']}", etag='"7"')
        self.assertError(response, body, 409, "revision_conflict")
        self.assertEqual(self.client.json("GET", f"/api/v1/collections/{collection['id']}")[0].status_code, 200)

    def test_missing_if_match_is_428_for_existing_records(self):
        program, _ = self.create_program("p", "1")
        collection, etag = self.create_collection("c")
        response, body = self.add_case(collection["id"], etag, "a")
        case_id = body["collection"]["cases"][0]["id"]
        case = {"name": "a", "source": "1", "expected": VALUE_2}
        for method, path, payload in (
            ("PUT", f"/api/v1/programs/{program['id']}", {"name": "p", "source": "2"}),
            ("DELETE", f"/api/v1/programs/{program['id']}", None),
            ("PUT", f"/api/v1/collections/{collection['id']}", {"name": "c"}),
            ("DELETE", f"/api/v1/collections/{collection['id']}", None),
            ("POST", f"/api/v1/collections/{collection['id']}/cases", {**case, "name": "b"}),
            ("PUT", f"/api/v1/collections/{collection['id']}/cases/{case_id}", case),
            ("DELETE", f"/api/v1/collections/{collection['id']}/cases/{case_id}", None),
        ):
            response, body = self.client.json(method, path, payload)
            self.assertError(response, body, 428, "invalid_request")
        # 428 is reported before the body is read.
        response = self.raw.put(f"/api/v1/programs/{program['id']}", data="{", content_type="application/json")
        self.assertEqual(response.status_code, 428)

    def test_malformed_if_match_is_400(self):
        program, _ = self.create_program("p", "1")
        for value in ('W/"1"', "*", '"one"', '"-1"', "1", '""', '"1'):
            response, body = self.client.json("PUT", f"/api/v1/programs/{program['id']}",
                                              {"name": "p", "source": "2"}, etag=value)
            self.assertError(response, body, 400, "invalid_request")

    def test_case_mutations_use_and_bump_collection_revision(self):
        collection, etag = self.create_collection("c")
        response, body = self.add_case(collection["id"], etag, "a")
        self.assertEqual(body["collection"]["revision"], 2)
        case_id = body["collection"]["cases"][0]["id"]
        stale = etag
        for method, payload in (("POST", {"name": "b", "source": "1", "expected": VALUE_2}),
                                ("PUT", {"name": "a2", "source": "1", "expected": VALUE_2}),
                                ("DELETE", None)):
            path = f"/api/v1/collections/{collection['id']}/cases"
            if method != "POST":
                path += f"/{case_id}"
            response, body = self.client.json(method, path, payload, etag=stale)
            self.assertError(response, body, 409, "revision_conflict")
            self.assertEqual(body["error"]["current_revision"], 2)
        _, body = self.client.json("GET", f"/api/v1/collections/{collection['id']}")
        self.assertEqual([c["name"] for c in body["collection"]["cases"]], ["a"])
        self.assertEqual(body["collection"]["revision"], 2)

    def test_failed_validation_does_not_mutate(self):
        program, etag = self.create_program("p", "1")
        response, body = self.client.json("PUT", f"/api/v1/programs/{program['id']}",
                                          {"name": "p", "source": ""}, etag=etag)
        self.assertError(response, body, 400, "invalid_request")
        _, body = self.client.json("GET", f"/api/v1/programs/{program['id']}")
        self.assertEqual(body["program"], program)

        collection, etag = self.create_collection("c")
        response, body = self.add_case(collection["id"], etag, "a")
        etag = response.headers["ETag"]
        before = body["collection"]
        response, body = self.add_case(collection["id"], etag, "a")
        self.assertError(response, body, 409, "duplicate_name")
        response, body = self.add_case(collection["id"], etag, "b", expected={"kind": "nope"})
        self.assertError(response, body, 400, "invalid_request")
        _, body = self.client.json("GET", f"/api/v1/collections/{collection['id']}")
        self.assertEqual(body["collection"], before)

    def test_returned_records_are_copies(self):
        program, _ = self.create_program("p", "1")
        _, body = self.client.json("GET", f"/api/v1/programs/{program['id']}")
        body["program"]["name"] = "changed"
        record = self.store.get_program(program["id"])
        record["name"] = "changed"
        self.assertEqual(self.store.get_program(program["id"])["name"], "p")


class T7Concurrency(ApiTestCase):
    def race(self, attempts):
        barrier = threading.Barrier(len(attempts))
        results = [None] * len(attempts)

        def run(index, fn):
            client = ApiClient(self.app)
            barrier.wait()
            results[index] = fn(client)

        threads = [threading.Thread(target=run, args=(i, fn)) for i, fn in enumerate(attempts)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        return results

    def test_same_revision_program_updates_exactly_one_wins(self):
        for round_number in range(20):
            program, etag = self.create_program(f"race{round_number}", "0")
            path = f"/api/v1/programs/{program['id']}"
            results = self.race([
                lambda c, s=str(n): c.json("PUT", path, {"name": program["name"], "source": s}, etag=etag)
                for n in range(4)
            ])
            statuses = sorted(response.status_code for response, _ in results)
            self.assertEqual(statuses, [200, 409, 409, 409])
            winner = next(body for response, body in results if response.status_code == 200)
            _, body = self.client.json("GET", path)
            self.assertEqual(body["program"]["revision"], 2)
            self.assertEqual(body["program"]["source"], winner["program"]["source"])

    def test_same_revision_case_appends_exactly_one_wins(self):
        collection, etag = self.create_collection("race")
        path = f"/api/v1/collections/{collection['id']}/cases"
        results = self.race([
            lambda c, n=n: c.json("POST", path, {"name": f"case{n}", "source": "1", "expected": VALUE_2},
                                  etag=etag)
            for n in range(4)
        ])
        statuses = sorted(response.status_code for response, _ in results)
        self.assertEqual(statuses, [201, 409, 409, 409])
        _, body = self.client.json("GET", f"/api/v1/collections/{collection['id']}")
        self.assertEqual((body["collection"]["revision"], len(body["collection"]["cases"])), (2, 1))

    def test_concurrent_creates_with_same_name_create_one(self):
        results = self.race([
            lambda c: c.json("POST", "/api/v1/programs", {"name": "dup", "source": "1"})
            for _ in range(4)
        ])
        statuses = sorted(response.status_code for response, _ in results)
        self.assertEqual(statuses, [201, 409, 409, 409])


class T8DeleteSemantics(ApiTestCase):
    def test_deleting_collection_removes_its_cases(self):
        collection, etag = self.create_collection("gone")
        response, body = self.add_case(collection["id"], etag, "a")
        etag = response.headers["ETag"]
        case_id = body["collection"]["cases"][0]["id"]
        self.assertEqual(self.client.request("DELETE", f"/api/v1/collections/{collection['id']}",
                                             etag=etag).status_code, 204)
        self.assertError(*self.client.json("GET", f"/api/v1/collections/{collection['id']}"),
                         404, "record_not_found")
        self.assertError(*self.client.json("DELETE", f"/api/v1/collections/{collection['id']}/cases/{case_id}",
                                           etag=etag), 404, "record_not_found")
        _, body = self.client.json("GET", "/api/v1/collections")
        self.assertEqual(body["items"], [])
        recreated, _ = self.create_collection("gone")
        self.assertEqual(recreated["cases"], [])

    def test_editing_or_deleting_program_leaves_case_snapshots(self):
        program, program_etag = self.create_program("source", "1 + 1")
        collection, etag = self.create_collection("snap")
        response, body = self.add_case(collection["id"], etag, "copy", program["source"])
        before = body["collection"]
        response, _ = self.client.json("PUT", f"/api/v1/programs/{program['id']}",
                                       {"name": "source", "source": "999"}, etag=program_etag)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(self.client.request("DELETE", f"/api/v1/programs/{program['id']}",
                                             etag=response.headers["ETag"]).status_code, 204)
        _, body = self.client.json("GET", f"/api/v1/collections/{collection['id']}")
        self.assertEqual(body["collection"], before)
        self.assertEqual(body["collection"]["cases"][0]["source"], "1 + 1")


if __name__ == "__main__":
    unittest.main()
