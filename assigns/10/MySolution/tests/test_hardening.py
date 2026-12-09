"""Regression tests for the security and durability edges of items 3, 5, 9, and 10."""

from __future__ import annotations

import re
import sqlite3
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from support import SOLUTION_DIR, ApiClient, build_app
from studio_db.auth import passwords
from studio_db.db import SCHEMA_VERSION, Database, restore_from, validate_backup

PASSWORD = "correct horse battery"
PASSWORD2 = "another solid phrase!!"


def session_cookie(response) -> str:
    for line in response.headers.getlist("Set-Cookie"):
        match = re.search(r"studio_session=([^;]+)", line)
        if match:
            return match.group(1)
    raise AssertionError("no session cookie")


class HardeningTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="a10-hard-")
        self.root = Path(self.tmp.name)
        self.app, self.config, self.db = build_app(self.root, auth_max_failures=20)
        self.client = ApiClient(self.app)

    def tearDown(self):
        self.db.close()
        self.tmp.cleanup()

    def signed_in(self, username):
        client = ApiClient(self.app)
        client.register(username, PASSWORD)
        response, _ = client.login(username, PASSWORD)
        self.assertEqual(response.status_code, 200)
        return client

    def create_program(self, client, name="p"):
        return client.json("POST", "/api/v1/programs", {"name": name, "source": "1"})

    # --- item 5: CSRF tokens are bound to one session ------------------------

    def test_page_reload_gets_session_bound_token(self):
        client = self.signed_in("reload")
        client.csrf = None  # new page: JS state gone, cookie kept
        response = client.http.get("/api/v1/auth/csrf", headers={"Origin": client.origin})
        self.assertTrue(response.get_json()["bound_to_session"])
        client.csrf = response.get_json()["csrf_token"]
        response, _ = self.create_program(client)
        self.assertEqual(response.status_code, 201)

    def test_anonymous_token_cannot_authorize_mutation(self):
        client = self.signed_in("anon")
        anonymous = ApiClient(self.app).refresh_csrf()
        client.csrf = anonymous
        response, body = self.create_program(client)
        self.assertEqual(response.status_code, 403)
        self.assertEqual(body["error"]["code"], "csrf_failed")

    def test_token_from_another_session_is_rejected(self):
        first = self.signed_in("twice")
        second = ApiClient(self.app)
        second.login("twice", PASSWORD)  # same account, different session
        first.csrf, second.csrf = second.csrf, first.csrf
        for client in (first, second):
            response, body = self.create_program(client)
            self.assertEqual(response.status_code, 403)
        other = self.signed_in("someone")
        other.csrf = first.csrf
        response, _ = self.create_program(other, "x")
        self.assertEqual(response.status_code, 403)

    def test_password_change_and_logout_retire_tokens(self):
        client = self.signed_in("rotate")
        old_token = client.csrf
        response, body = client.json(
            "PUT", "/api/v1/auth/password",
            {"current_password": PASSWORD, "new_password": PASSWORD2},
        )
        self.assertEqual(response.status_code, 200)
        self.assertNotEqual(body["csrf_token"], old_token)
        client.csrf = old_token
        response, _ = self.create_program(client)
        self.assertEqual(response.status_code, 403)
        client.csrf = body["csrf_token"]
        response, _ = self.create_program(client)
        self.assertEqual(response.status_code, 201)

        token = client.csrf
        client.json("POST", "/api/v1/auth/logout", body={})
        remaining = self.db.execute(
            "SELECT COUNT(*) FROM csrf_contexts WHERE account_id IS NOT NULL"
        ).fetchone()[0]
        self.assertEqual(remaining, 0)
        client.csrf = token
        response, _ = client.json("POST", "/api/v1/auth/login",
                                  {"username": "rotate", "password": PASSWORD2})
        self.assertEqual(response.status_code, 403)

    def test_login_while_signed_in_uses_session_token(self):
        client = self.signed_in("again")
        client.refresh_csrf()  # bound to the live session
        response, body = client.json("POST", "/api/v1/auth/login",
                                     {"username": "again", "password": PASSWORD})
        self.assertEqual(response.status_code, 200)

    def test_security_headers(self):
        response = self.app.test_client().get("/api/v1/health")
        self.assertEqual(response.headers["X-Content-Type-Options"], "nosniff")
        self.assertEqual(response.headers["X-Frame-Options"], "DENY")
        self.assertEqual(response.headers["Cache-Control"], "no-store")

    # --- item 9: throttling cannot be dodged with forged headers -------------

    def test_forwarded_headers_ignored_unless_trusted(self):
        self.config.auth_max_failures = 3
        statuses = []
        for i in range(4):
            self.client.refresh_csrf()
            response = self.client.http.post(
                "/api/v1/auth/login",
                json={"username": f"ghost{i}", "password": "wrong-password!!!!"},
                headers={"Origin": self.client.origin, "X-CSRF-Token": self.client.csrf,
                         "X-Forwarded-For": f"203.0.113.{i}",
                         "CF-Connecting-IP": f"198.51.100.{i}"},
            )
            statuses.append(response.status_code)
        self.assertEqual(statuses, [401, 401, 401, 429])

    def test_trusted_proxy_keys_by_real_client(self):
        self.db.close()
        self.app, self.config, self.db = build_app(
            self.root / "proxy", auth_max_failures=3, trust_proxy_headers=True
        )
        client = ApiClient(self.app)
        statuses = []
        for i in range(4):
            client.refresh_csrf()
            response = client.http.post(
                "/api/v1/auth/login",
                json={"username": f"ghost{i}", "password": "wrong-password!!!!"},
                headers={"Origin": client.origin, "X-CSRF-Token": client.csrf,
                         "CF-Connecting-IP": f"198.51.100.{i}"},
            )
            statuses.append(response.status_code)
        self.assertEqual(statuses, [401, 401, 401, 401])

    def test_password_change_is_throttled(self):
        self.config.auth_max_failures = 3
        client = self.signed_in("pwthrottle")
        statuses = []
        for _ in range(4):
            response, _ = client.json(
                "PUT", "/api/v1/auth/password",
                {"current_password": "not-the-password!!", "new_password": PASSWORD2},
            )
            statuses.append(response.status_code)
        self.assertEqual(statuses, [401, 401, 401, 429])

    def test_lockout_delay_escalates_within_window(self):
        self.config.auth_max_failures = 2
        self.config.auth_base_delay_seconds = 0.3
        self.config.auth_max_delay_seconds = 5
        self.client.register("escalate", PASSWORD)
        self.client.login("escalate", "wrong-password!!!!")
        self.client.login("escalate", "wrong-password!!!!")  # locks for 0.3s
        response, body = self.client.login("escalate", "wrong-password!!!!")
        self.assertEqual(response.status_code, 429)
        time.sleep(0.5)
        self.client.login("escalate", "wrong-password!!!!")  # lock expired; count kept
        row = self.db.execute(
            "SELECT failures, locked_until FROM auth_attempts WHERE key = 'user:escalate'"
        ).fetchone()
        self.assertEqual(row["failures"], 3)  # third failure: delay doubles to 0.6s
        response, body = self.client.login("escalate", PASSWORD)
        self.assertEqual(response.status_code, 429)
        time.sleep(0.8)
        response, _ = self.client.login("escalate", PASSWORD)
        self.assertEqual(response.status_code, 200)

    # --- items 2 and 9: oversized candidates do no hashing work --------------

    def test_oversized_login_password_skips_argon2(self):
        self.client.register("bigpw", PASSWORD)
        with mock.patch.object(passwords, "verify_password",
                               wraps=passwords.verify_password) as verify:
            response, body = self.client.login("bigpw", "x" * 10_000)
            self.assertEqual(response.status_code, 401)
            self.assertEqual(body["error"]["code"], "authentication_failed")
            verify.assert_not_called()
            response, _ = self.client.login("bigpw", PASSWORD)
            self.assertEqual(response.status_code, 200)
            verify.assert_called_once()

    # --- item 10: backups carry no sessions; restore signs everyone out ------

    def test_backup_has_no_session_material_and_restore_revokes(self):
        client = self.signed_in("bakuser")
        response, login_body = client.login("bakuser", PASSWORD)
        cookie = session_cookie(response)
        self.create_program(client, "kept")
        backup = self.root / "backups" / "b.db"
        self.db.backup_to(backup)

        probe = sqlite3.connect(backup)
        try:
            for table in ("sessions", "csrf_contexts", "auth_attempts", "list_snapshots"):
                count = probe.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
                self.assertEqual(count, 0, table)
            self.assertEqual(probe.execute("SELECT COUNT(*) FROM accounts").fetchone()[0], 1)
            self.assertEqual(probe.execute("SELECT COUNT(*) FROM programs").fetchone()[0], 1)
        finally:
            probe.close()
        raw = backup.read_bytes()
        self.assertNotIn(cookie.encode(), raw)

        self.db.close()
        restore_from(backup, self.config.database_path)
        self.app, self.config, self.db = build_app(self.root)
        stale = ApiClient(self.app)
        stale.http.set_cookie("studio_session", cookie)
        response, _ = stale.json("GET", "/api/v1/auth/me", csrf=False, origin=False)
        self.assertEqual(response.status_code, 401)
        fresh = ApiClient(self.app)
        fresh.login("bakuser", PASSWORD)
        response, body = fresh.json("GET", "/api/v1/programs", csrf=False, origin=False)
        self.assertEqual([item["name"] for item in body["items"]], ["kept"])

    def test_bad_backup_is_rejected_and_live_db_untouched(self):
        self.signed_in("liveuser")
        garbage = self.root / "garbage.db"
        garbage.write_bytes(b"this is not a sqlite database" * 100)
        self.db.close()
        before = self.config.database_path.read_bytes()
        with self.assertRaises(Exception):
            restore_from(garbage, self.config.database_path)
        with self.assertRaises(Exception):
            validate_backup(self.root / "missing.db")
        self.assertEqual(self.config.database_path.read_bytes(), before)
        self.app, self.config, self.db = build_app(self.root)
        response, _ = ApiClient(self.app).login("liveuser", PASSWORD)
        self.assertEqual(response.status_code, 200)

    def test_v1_database_migrates_in_place(self):
        path = self.root / "old" / "studio.db"
        path.parent.mkdir()
        conn = sqlite3.connect(path)
        conn.executescript(
            "CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);"
            "INSERT INTO meta VALUES ('schema_version', '1');"
            "CREATE TABLE csrf_contexts (token_hash TEXT PRIMARY KEY, account_id TEXT,"
            " created_at TEXT NOT NULL, expires_at TEXT NOT NULL);"
            "INSERT INTO csrf_contexts VALUES ('h', NULL, 'now', 'later');"
        )
        conn.commit()
        conn.close()
        db = Database(path)
        try:
            self.assertEqual(db.schema_version(), SCHEMA_VERSION)
            columns = {r["name"] for r in db.execute("PRAGMA table_info(csrf_contexts)")}
            self.assertIn("session_hash", columns)
            self.assertEqual(db.execute("SELECT COUNT(*) FROM csrf_contexts").fetchone()[0], 0)
        finally:
            db.close()


class LogDisclosureTests(unittest.TestCase):
    """Item 4: a real server's access and application logs carry no secrets."""

    def test_full_auth_flow_logs_no_secrets(self):
        import http.cookiejar
        import json
        import logging
        import threading
        import urllib.request

        from werkzeug.serving import make_server

        records: list[str] = []

        class Collect(logging.Handler):
            def emit(self, record):
                records.append(self.format(record))

        handler = Collect(level=logging.DEBUG)
        root = logging.getLogger()
        old_level = root.level
        root.addHandler(handler)
        root.setLevel(logging.DEBUG)
        tmp = tempfile.TemporaryDirectory(prefix="a10-logs-")
        server = make_server("127.0.0.1", 0, None)
        port = server.server_port
        server.server_close()
        origin = f"http://127.0.0.1:{port}"
        app, config, db = build_app(Path(tmp.name), app_origin=origin,
                                    allowed_origins=frozenset({origin}))
        server = make_server("127.0.0.1", port, app, threaded=True)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        jar = http.cookiejar.CookieJar()
        opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar))
        secrets: list[str] = [PASSWORD, PASSWORD2]

        def call(method, path, body=None, token=None):
            request = urllib.request.Request(
                origin + path, method=method,
                data=None if body is None else json.dumps(body).encode(),
                headers={"Content-Type": "application/json", "Origin": origin,
                         **({"X-CSRF-Token": token} if token else {})},
            )
            try:
                with opener.open(request, timeout=30) as response:
                    return json.loads(response.read() or b"null")
            except urllib.error.HTTPError as error:
                with error:
                    return json.loads(error.read() or b"null")

        try:
            token = call("GET", "/api/v1/auth/csrf")["csrf_token"]
            secrets.append(token)
            call("POST", "/api/v1/auth/register", {"username": "logger", "password": PASSWORD}, token)
            call("POST", "/api/v1/auth/login", {"username": "logger", "password": "wrong-password!!!"},
                 token)
            token = call("GET", "/api/v1/auth/csrf")["csrf_token"]
            body = call("POST", "/api/v1/auth/login", {"username": "logger", "password": PASSWORD},
                        token)
            token = body["csrf_token"]
            secrets.append(token)
            secrets.extend(cookie.value for cookie in jar)
            call("POST", "/api/v1/programs", {"name": "p", "source": "1"}, token)
            body = call("PUT", "/api/v1/auth/password",
                        {"current_password": PASSWORD, "new_password": PASSWORD2}, token)
            secrets.append(body["csrf_token"])
            secrets.extend(cookie.value for cookie in jar)
            call("POST", "/api/v1/auth/logout", {}, body["csrf_token"])
            verifier = db.execute("SELECT password_verifier FROM accounts").fetchone()[0]
            secrets.append(verifier)
            secrets.append(verifier.split("$")[-1])  # the hash part alone
        finally:
            server.shutdown()
            thread.join(timeout=5)
            server.server_close()
            root.removeHandler(handler)
            root.setLevel(old_level)
            db.close()
            tmp.cleanup()

        text = "\n".join(records)
        self.assertIn("/api/v1/auth/login", text)  # access log really was captured
        for secret in secrets:
            self.assertNotIn(secret, text)


CRASH_SCRIPT = r"""
import os, sys
sys.path.insert(0, sys.argv[1])
from studio_db.db import Database
db = Database(sys.argv[2])
with db.lock():
    db.begin()
    db.execute("INSERT INTO meta(key, value) VALUES (?, 'x')", (sys.argv[3],))
    if sys.argv[4] == "commit":
        db.commit()
    os._exit(9)  # hard kill: no rollback, no close, no atexit
"""


class CrashTests(unittest.TestCase):
    """A real process dies mid-transaction or right after commit."""

    def run_crash(self, db_path, key, mode):
        completed = subprocess.run(
            [sys.executable, "-c", CRASH_SCRIPT, str(SOLUTION_DIR), str(db_path), key, mode],
            capture_output=True, text=True, timeout=60,
        )
        self.assertEqual(completed.returncode, 9, completed.stderr)

    def test_killed_process_keeps_committed_and_drops_uncommitted(self):
        with tempfile.TemporaryDirectory(prefix="a10-crash-") as tmp:
            db_path = Path(tmp) / "studio.db"
            Database(db_path).close()
            self.run_crash(db_path, "uncommitted", "open")
            self.run_crash(db_path, "committed", "commit")
            db = Database(db_path)
            try:
                keys = {row[0] for row in db.execute("SELECT key FROM meta")}
                self.assertIn("committed", keys)
                self.assertNotIn("uncommitted", keys)
                self.assertEqual(db.integrity_check(), "ok")
            finally:
                db.close()


if __name__ == "__main__":
    unittest.main()
