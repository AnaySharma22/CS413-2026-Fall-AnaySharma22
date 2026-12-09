"""Item 11: authenticated end-to-end flow with real LAMBDA3 + unsaved-edit preservation."""

from __future__ import annotations

import json
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path

from werkzeug.serving import WSGIRequestHandler, make_server

from support import SOLUTION_DIR, ApiClient, build_app

PASSWORD = "correct horse battery"
TESTS_DIR = Path(__file__).resolve().parent
NODE = shutil.which("node")
ASSIGN07 = SOLUTION_DIR.parents[1] / "07" / "MySolution"
if str(ASSIGN07) not in sys.path:
    sys.path.insert(0, str(ASSIGN07))

from serve_lambda import create_lambda_app  # noqa: E402


class QuietHandler(WSGIRequestHandler):
    def log_request(self, *args, **kwargs):
        pass


def free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


class LiveServer:
    def __init__(self, app, port: int = 0):
        self.server = make_server("127.0.0.1", port, app, threaded=True,
                                  request_handler=QuietHandler)
        self.port = self.server.server_port
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)

    def __enter__(self):
        self.thread.start()
        return self

    def __exit__(self, *exc):
        self.server.shutdown()
        self.thread.join(timeout=5)
        self.server.server_close()


class IntegrationTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="a10-int-")
        self.app, self.config, self.db = build_app(Path(self.tmp.name))
        self.client = ApiClient(self.app)
        self.lambda_http = create_lambda_app().test_client()

    def tearDown(self):
        self.db.close()
        self.tmp.cleanup()

    def rpc(self, method, source, call_id):
        response = self.lambda_http.post(
            "/rpc",
            data=json.dumps(
                {
                    "jsonrpc": "2.0",
                    "method": method,
                    "params": {"source": source},
                    "id": call_id,
                }
            ),
            content_type="application/json",
        )
        self.assertEqual(response.status_code, 200)
        return response.get_json()

    def test_authenticated_collection_run_against_lambda3(self):
        self.client.register("runner", PASSWORD)
        self.client.login("runner", PASSWORD)
        response, body = self.client.json(
            "POST", "/api/v1/programs", {"name": "two", "source": "1 + 1"}
        )
        self.assertEqual(response.status_code, 201)
        program_id = body["program"]["id"]
        response, body = self.client.json(
            "GET", f"/api/v1/programs/{program_id}", csrf=False, origin=False
        )
        self.assertEqual(body["program"]["source"], "1 + 1")

        response, body = self.client.json("POST", "/api/v1/collections", {"name": "suite"})
        cid = body["collection"]["id"]
        etag = response.headers["ETag"]
        cases = [
            ("sum", "1 + 1", {"kind": "value", "value": "2"}),
            ("bad", "if then", {"kind": "error", "category": "syntax"}),
            ("ill-typed", "1 + true", {"kind": "error", "category": "type"}),
        ]
        for name, source, expected in cases:
            response, body = self.client.json(
                "POST",
                f"/api/v1/collections/{cid}/cases",
                {"name": name, "source": source, "expected": expected},
                etag=etag,
            )
            etag = response.headers["ETag"]

        response, body = self.client.json(
            "GET", f"/api/v1/collections/{cid}", csrf=False, origin=False
        )
        codes = {"syntax": -32010, "type": -32011}
        results = []
        for case in body["collection"]["cases"]:
            expected = case["expected"]
            method = "lambda.typecheck" if expected["kind"] == "error" else "lambda.interpret"
            rpc = self.rpc(method, case["source"], case["id"])
            self.assertEqual(rpc["id"], case["id"])
            if expected["kind"] == "value":
                results.append(rpc["result"]["value"] == expected["value"])
            else:
                results.append(rpc.get("error", {}).get("code") == codes[expected["category"]])
        self.assertEqual(results, [True, True, True])

    def test_failed_save_after_logout_leaves_server_copy(self):
        self.client.register("keep", PASSWORD)
        self.client.login("keep", PASSWORD)
        response, body = self.client.json(
            "POST", "/api/v1/programs", {"name": "draft", "source": "1"}
        )
        pid = body["program"]["id"]
        etag = response.headers["ETag"]
        self.client.json("POST", "/api/v1/auth/logout", body={})
        response, body = self.client.json(
            "PUT",
            f"/api/v1/programs/{pid}",
            {"name": "draft", "source": "unsaved local text"},
            etag=etag,
        )
        self.assertEqual(response.status_code, 401)
        self.assertEqual(body["error"]["code"], "authentication_required")
        self.client.login("keep", PASSWORD)
        response, body = self.client.json(
            "GET", f"/api/v1/programs/{pid}", csrf=False, origin=False
        )
        self.assertEqual(body["program"]["source"], "1")

    def test_studio_pages_and_static_adapters_exist(self):
        raw = self.app.test_client()
        for path in ("/", "/signin", "/register", "/studio",
                     "/static/auth.js", "/static/storage.js", "/static/app.js"):
            response = raw.get(path)
            try:
                self.assertEqual(response.status_code, 200, path)
            finally:
                response.close()


@unittest.skipUnless(NODE, "node is not on PATH")
class LiveStudioFlowTests(unittest.TestCase):
    """Real servers on local ports, driven by static/auth.js + static/storage.js under Node."""

    def test_studio_flow_end_to_end(self):
        tmp = tempfile.TemporaryDirectory(prefix="a10-live-")
        port = free_port()
        origin = f"http://127.0.0.1:{port}"
        app, config, db = build_app(
            Path(tmp.name),
            app_origin=origin,
            allowed_origins=frozenset({origin}),
        )
        try:
            with LiveServer(app, port) as studio, LiveServer(create_lambda_app()) as lam:
                dead = free_port()
                completed = subprocess.run(
                    [NODE, str(TESTS_DIR / "studio_flow.mjs"), origin,
                     f"http://127.0.0.1:{lam.port}/rpc", f"http://127.0.0.1:{dead}/rpc"],
                    capture_output=True, text=True, timeout=120,
                )
                self.assertEqual(completed.returncode, 0, completed.stderr)
                out = json.loads(completed.stdout)
        finally:
            db.close()
            tmp.cleanup()

        self.assertTrue(out["register"]["ok"])
        self.assertEqual(out["login"], {"ok": True, "value": "alice"})
        self.assertTrue(out["cookieHiddenFromJs"])
        # After a page reload the studio fetches a session-bound CSRF token and saves.
        self.assertEqual(out["saveAfterReload"], {"status": 201, "revision": 1})

        self.assertEqual(out["run"]["passed"], 3)
        self.assertEqual(out["run"]["failed"], 1)
        details = {r["name"]: (r["passed"], r["detail"]) for r in out["run"]["results"]}
        self.assertEqual(details["fact-5"], (True, "value:120"))
        self.assertEqual(details["syntax"], (True, "error:syntax"))
        self.assertEqual(details["type"], (True, "error:type"))
        self.assertEqual(details["wrong-on-purpose"], (False, 'got "4" expected "5"'))
        self.assertTrue(all(d.startswith("transport:") for d in out["unreachable"]))

        self.assertEqual(out["crossAccountRead"], {"ok": False, "code": "record_not_found",
                                                   "status": 404})
        self.assertEqual(out["crossAccountList"], 0)

        self.assertEqual(out["saveWithRevokedSession"]["status"], 401)
        self.assertEqual(out["saveWithRevokedSession"]["code"], "authentication_required")
        self.assertEqual(out["wrongPasswordReauth"]["status"], 401)
        self.assertEqual(out["reauth"], {"ok": True, "value": "alice"})
        self.assertTrue(out["saveAfterReauth"]["ok"])
        self.assertEqual(out["saveAfterReauth"]["value"]["revision"], 2)
        self.assertTrue(out["draftMatches"])

        self.assertEqual(out["staleSave"]["code"], "revision_conflict")
        self.assertEqual(out["afterLogout"]["status"], 401)
        self.assertFalse(out["afterLogoutCookie"])

        self.assertEqual(out["safeNext"]["/studio"], "/studio")
        self.assertEqual(out["safeNext"]["/studio?x=1"], "/studio?x=1")
        for hostile in ("//evil.example", "https://evil.example/", "/\\evil.example", "", "null"):
            self.assertEqual(out["safeNext"][hostile], "/studio", hostile)


class StudioPageWiringTests(unittest.TestCase):
    """The studio page re-authenticates in place instead of navigating away."""

    def test_reauth_form_is_inline(self):
        studio = (SOLUTION_DIR / "static" / "studio.html").read_text(encoding="utf-8")
        app_js = (SOLUTION_DIR / "static" / "app.js").read_text(encoding="utf-8")
        self.assertIn('<form id="signin-prompt"', studio)
        self.assertIn('id="reauth-password"', studio)
        self.assertNotIn('href="/signin?next=/studio"', studio)
        self.assertIn('ui.signinPrompt.addEventListener("submit"', app_js)
        self.assertIn("auth.login(", app_js)


if __name__ == "__main__":
    unittest.main()
