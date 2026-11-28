"""Studio-level integration: the database API plus the real Assign07 LAMBDA3 service."""

from __future__ import annotations

import json
import shutil
import socket
import subprocess
import threading
import unittest
from pathlib import Path

from werkzeug.serving import WSGIRequestHandler, make_server

from support import ApiClient, build_app

from serve_lambda import STUDIO_ORIGINS, create_lambda_app

TESTS_DIR = Path(__file__).resolve().parent
NODE = shutil.which("node")


def compare_expectation(expected: dict, rpc_body: dict) -> tuple[bool, str]:
    """The comparison rules of static/storage.js runCaseAgainstLambda."""
    if "error" in rpc_body:
        code = rpc_body["error"]["code"]
        category = "syntax" if code == -32010 else "type" if code == -32011 else None
        if expected.get("kind") == "error" and category == expected.get("category"):
            return True, f"error:{category}"
        return False, f"rpc error {code}: {rpc_body['error'].get('message')}"
    if expected.get("kind") == "value":
        value = rpc_body.get("result", {}).get("value")
        if value == expected.get("value"):
            return True, f"value:{value}"
        return False, f"got {value!r} expected {expected.get('value')!r}"
    return False, f"expected error but got value {rpc_body.get('result', {}).get('value')}"


class StudioIntegrationTests(unittest.TestCase):
    """Through Flask test clients: save, reload, build a collection, run it on LAMBDA3."""

    def setUp(self):
        self.db = ApiClient(build_app())
        self.lambda_http = create_lambda_app().test_client()

    def rpc(self, method: str, source: str, call_id):
        response = self.lambda_http.post(
            "/rpc",
            data=json.dumps({"jsonrpc": "2.0", "method": method,
                             "params": {"source": source}, "id": call_id}),
            content_type="application/json",
        )
        self.assertEqual(response.status_code, 200)
        return response.get_json()

    def test_save_reload_and_run_collection_against_lambda3(self):
        response, body = self.db.json(
            "POST", "/api/v1/programs", {"name": "two", "source": "1 + 1", "description": "demo"}
        )
        self.assertEqual(response.status_code, 201)
        program_id = body["program"]["id"]
        etag = response.headers["ETag"]
        response, body = self.db.json("GET", f"/api/v1/programs/{program_id}")
        self.assertEqual(body["program"]["source"], "1 + 1")
        self.assertEqual(response.headers["ETag"], etag)

        response, body = self.db.json("POST", "/api/v1/collections", {"name": "demo-suite"})
        collection_id = body["collection"]["id"]
        etag = response.headers["ETag"]
        cases = [
            ("sum", "1 + 1", {"kind": "value", "value": "2"}),
            ("bad-syntax", "if then", {"kind": "error", "category": "syntax"}),
            ("bad-type", "1 + true", {"kind": "error", "category": "type"}),
            ("wrong", "2 + 2", {"kind": "value", "value": "5"}),
            ("after-wrong", "3 * 4", {"kind": "value", "value": "12"}),
        ]
        for name, source, expected in cases:
            response, _ = self.db.json(
                "POST", f"/api/v1/collections/{collection_id}/cases",
                {"name": name, "source": source, "expected": expected}, etag=etag,
            )
            self.assertEqual(response.status_code, 201)
            etag = response.headers["ETag"]

        _, body = self.db.json("GET", f"/api/v1/collections/{collection_id}")
        results = []
        for case in body["collection"]["cases"]:
            method = "lambda.typecheck" if case["expected"]["kind"] == "error" else "lambda.interpret"
            passed, detail = compare_expectation(case["expected"], self.rpc(method, case["source"], case["id"]))
            results.append((case["name"], passed, detail))

        self.assertEqual(
            [(name, passed) for name, passed, _ in results],
            [("sum", True), ("bad-syntax", True), ("bad-type", True),
             ("wrong", False), ("after-wrong", True)],
        )
        self.assertEqual(results[3][2], "got '4' expected '5'")

    def test_lambda_launcher_answers_cors_preflight_for_studio_origin(self):
        origin = sorted(STUDIO_ORIGINS)[0]
        response = self.lambda_http.options(
            "/rpc",
            headers={"Origin": origin, "Access-Control-Request-Method": "POST",
                     "Access-Control-Request-Headers": "content-type"},
        )
        self.assertEqual(response.status_code, 204)
        self.assertEqual(response.headers["Access-Control-Allow-Origin"], origin)
        self.assertIn("POST", response.headers["Access-Control-Allow-Methods"])
        self.assertIn("Content-Type", response.headers["Access-Control-Allow-Headers"])
        response = self.lambda_http.post(
            "/rpc", headers={"Origin": origin}, content_type="application/json",
            data=json.dumps({"jsonrpc": "2.0", "method": "service.health", "id": 1}),
        )
        self.assertEqual(response.headers["Access-Control-Allow-Origin"], origin)
        response = self.lambda_http.post(
            "/rpc", headers={"Origin": "http://evil.example"}, content_type="application/json",
            data=json.dumps({"jsonrpc": "2.0", "method": "service.health", "id": 1}),
        )
        self.assertNotIn("Access-Control-Allow-Origin", response.headers)


class QuietHandler(WSGIRequestHandler):
    def log_request(self, *args, **kwargs):
        pass


class LiveServer:
    def __init__(self, app):
        self.server = make_server("127.0.0.1", 0, app, threaded=True, request_handler=QuietHandler)
        self.port = self.server.server_port
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)

    def __enter__(self):
        self.thread.start()
        return self

    def __exit__(self, *exc):
        self.server.shutdown()
        self.thread.join(timeout=5)


def closed_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


@unittest.skipUnless(NODE, "node is not on PATH")
class LiveStudioAdapterTests(unittest.TestCase):
    """Real HTTP servers on local ports, driven by static/storage.js under Node."""

    def test_studio_adapter_end_to_end(self):
        with LiveServer(build_app()) as db, LiveServer(create_lambda_app()) as lam:
            completed = subprocess.run(
                [NODE, str(TESTS_DIR / "studio_flow.mjs"),
                 f"http://127.0.0.1:{db.port}/api/v1",
                 f"http://127.0.0.1:{lam.port}/rpc",
                 f"http://127.0.0.1:{closed_port()}/rpc"],
                capture_output=True, text=True, timeout=120,
            )
        self.assertEqual(completed.returncode, 0, completed.stderr)
        out = json.loads(completed.stdout)

        self.assertEqual(out["programReload"], {"sameSource": True, "sameEtag": True, "listed": True})
        self.assertEqual(out["programEdit"], {"etag": '"2"', "revision": 2})
        self.assertEqual(out["staleSave"]["code"], "revision_conflict")
        self.assertEqual(out["staleSave"]["currentRevision"], 2)
        self.assertTrue(out["afterStale"])

        self.assertEqual(out["collection"]["caseNames"],
                         ["fact-5", "syntax", "type", "wrong-on-purpose", "after-failure"])
        self.assertEqual(out["collection"]["revision"], 9)
        self.assertEqual(out["collection"]["etag"], '"9"')

        results = {item["name"]: item for item in out["run"]["results"]}
        self.assertEqual([item["name"] for item in out["run"]["results"]], out["collection"]["caseNames"])
        self.assertEqual(results["fact-5"]["detail"], "value:120")
        self.assertEqual(results["syntax"]["detail"], "error:syntax")
        self.assertEqual(results["type"]["detail"], "error:type")
        self.assertFalse(results["wrong-on-purpose"]["passed"])
        self.assertTrue(results["after-failure"]["passed"])
        self.assertEqual((out["run"]["passed"], out["run"]["failed"]), (4, 1))
        self.assertTrue(all(item["caseId"] for item in out["run"]["results"]))

        self.assertEqual((out["unreachable"]["passed"], out["unreachable"]["failed"]), (0, 5))
        self.assertTrue(all(d.startswith("transport:") for d in out["unreachable"]["details"]))


if __name__ == "__main__":
    unittest.main()
