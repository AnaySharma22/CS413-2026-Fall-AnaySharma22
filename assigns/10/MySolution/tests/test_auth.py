"""Items 1–5 and 9: registration, credentials, sessions, secrets, CSRF, throttling."""

from __future__ import annotations

import re
import tempfile
import time
import unicodedata
import unittest
from pathlib import Path

from support import ApiClient, build_app
from studio_db.auth.tokens import hash_token

PASSWORD = "correct horse battery"
PASSWORD2 = "another solid phrase!!"


class AuthTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="a10-auth-")
        self.app, self.config, self.db = build_app(
            Path(self.tmp.name),
            auth_max_failures=20,
            auth_base_delay_seconds=0.4,
            auth_max_delay_seconds=1.0,
            auth_window_seconds=60,
            session_idle_seconds=30 * 60,
            session_absolute_seconds=12 * 60 * 60,
        )
        self.client = ApiClient(self.app)

    def tearDown(self):
        self.db.close()
        self.tmp.cleanup()

    # --- item 1 ------------------------------------------------------------

    def test_registration_validation_and_duplicates(self):
        response, body = self.client.register("ab", PASSWORD)
        self.assertEqual(response.status_code, 400)
        response, body = self.client.register("_bad", PASSWORD)
        self.assertEqual(response.status_code, 400)
        response, body = self.client.register("ok_user", "short")
        self.assertEqual(response.status_code, 400)
        self.assertIn("at least 15", body["error"]["message"])
        response, body = self.client.register("ok_user", "passwordpassword")
        self.assertEqual(response.status_code, 400)
        self.assertIn("common", body["error"]["message"])

        response, body = self.client.register("Alice", PASSWORD)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(body["status"], "ok")
        # Duplicate (case-insensitive) looks identical.
        response, dup = self.client.register("alice", PASSWORD2)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(dup, body)

    def test_password_nfc_normalization_and_change(self):
        # café with combining accent vs precomposed
        combining = "password" + "e\u0301" + "!!!!!!"  # >15
        precomposed = unicodedata.normalize("NFC", combining)
        self.assertNotEqual(combining, precomposed)
        self.client.register("nfcuser", combining)
        response, body = self.client.login("nfcuser", precomposed)
        self.assertEqual(response.status_code, 200)

        response, body = self.client.json(
            "PUT",
            "/api/v1/auth/password",
            {"current_password": precomposed, "new_password": PASSWORD2},
        )
        self.assertEqual(response.status_code, 200)
        self.assertIn("csrf_token", body)
        # Old password fails; new works on a fresh client.
        other = ApiClient(self.app)
        response, body = other.login("nfcuser", precomposed)
        self.assertEqual(response.status_code, 401)
        response, body = other.login("nfcuser", PASSWORD2)
        self.assertEqual(response.status_code, 200)

    # --- item 2 ------------------------------------------------------------

    def test_login_success_and_generic_failures(self):
        self.client.register("bob", PASSWORD)
        bad_pw = self.client.login("bob", "definitely-wrong!!")
        bad_user = self.client.login("nobody_here", PASSWORD)
        self.assertEqual(bad_pw[0].status_code, 401)
        self.assertEqual(bad_user[0].status_code, 401)
        self.assertEqual(bad_pw[1]["error"]["code"], "authentication_failed")
        self.assertEqual(bad_pw[1]["error"]["message"], bad_user[1]["error"]["message"])

        response, body = self.client.login("bob", PASSWORD)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(body["user"]["username"], "bob")

    def test_malformed_verifier_fails_closed(self):
        self.client.register("broken", PASSWORD)
        self.db.execute(
            "UPDATE accounts SET password_verifier = ? WHERE username_normalized = ?",
            ("not-a-valid-argon2-hash", "broken"),
        )
        response, body = self.client.login("broken", PASSWORD)
        self.assertEqual(response.status_code, 401)
        self.assertEqual(body["error"]["code"], "authentication_failed")
        text = response.get_data(as_text=True).lower()
        self.assertNotIn("argon", text)
        self.assertNotIn("verifier", text)

    # --- item 3 ------------------------------------------------------------

    def test_session_cookie_flags_rotation_logout_and_restart(self):
        self.client.register("carol", PASSWORD)
        response, body = self.client.login("carol", PASSWORD)
        cookies = response.headers.getlist("Set-Cookie")
        self.assertTrue(cookies)
        cookie = cookies[0]
        self.assertIn("HttpOnly", cookie)
        self.assertIn("SameSite=Lax", cookie)
        self.assertIn("Path=/", cookie)
        self.assertNotIn("Secure", cookie)  # loopback HTTP default
        first_token = re.search(r"studio_session=([^;]+)", cookie).group(1)

        # Second login rotates: previous cookie is revoked.
        again = ApiClient(self.app)
        # Seed the previous cookie onto this client, then login.
        again.http.set_cookie("studio_session", first_token)
        response, body = again.login("carol", PASSWORD)
        self.assertEqual(response.status_code, 200)
        # Old session no longer works.
        stale = ApiClient(self.app)
        stale.http.set_cookie("studio_session", first_token)
        response, body = stale.json("GET", "/api/v1/auth/me", csrf=False, origin=False)
        self.assertEqual(response.status_code, 401)

        # Logout revokes current session.
        response, _ = again.json("POST", "/api/v1/auth/logout", body={})
        self.assertEqual(response.status_code, 200)
        response, body = again.json("GET", "/api/v1/auth/me", csrf=False, origin=False)
        self.assertEqual(response.status_code, 401)

    def test_session_expiry_enforced(self):
        self.db.close()
        self.app, self.config, self.db = build_app(
            Path(self.tmp.name) / "exp",
            session_idle_seconds=1,
            session_absolute_seconds=2,
        )
        self.client = ApiClient(self.app)
        self.client.register("expire", PASSWORD)
        self.client.login("expire", PASSWORD)
        response, body = self.client.json("GET", "/api/v1/auth/me", csrf=False, origin=False)
        self.assertEqual(response.status_code, 200)
        time.sleep(1.2)
        response, body = self.client.json("GET", "/api/v1/auth/me", csrf=False, origin=False)
        self.assertEqual(response.status_code, 401)

    def test_sessions_survive_restart_until_expiry(self):
        root = Path(self.tmp.name) / "restart"
        app1, config, db1 = build_app(root)
        client = ApiClient(app1)
        client.register("zoe", PASSWORD)
        response, _ = client.login("zoe", PASSWORD)
        cookie = re.search(
            r"studio_session=([^;]+)", response.headers.getlist("Set-Cookie")[0]
        ).group(1)
        db1.close()

        app2, _, db2 = build_app(root)
        client2 = ApiClient(app2)
        client2.http.set_cookie("studio_session", cookie)
        response, body = client2.json("GET", "/api/v1/auth/me", csrf=False, origin=False)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(body["user"]["username"], "zoe")
        db2.close()

    # --- item 4 ------------------------------------------------------------

    def test_missing_malformed_revoked_sessions_and_no_secret_leak(self):
        response, body = self.client.json("GET", "/api/v1/auth/me", csrf=False, origin=False)
        self.assertEqual(response.status_code, 401)

        self.client.http.set_cookie("studio_session", "not-a-real-token")
        response, body = self.client.json("GET", "/api/v1/auth/me", csrf=False, origin=False)
        self.assertEqual(response.status_code, 401)

        self.client.register("dave", PASSWORD)
        response, body = self.client.login("dave", PASSWORD)
        raw = response.get_data(as_text=True).lower()
        self.assertNotIn("password_verifier", raw)
        self.assertNotIn(PASSWORD.lower(), raw)
        # CSRF token is returned once by design for the browser; session id is not.
        self.assertNotIn("studio_session=", raw)
        cookie = response.headers.getlist("Set-Cookie")[0]
        token = re.search(r"studio_session=([^;]+)", cookie).group(1)
        self.db.execute(
            "UPDATE sessions SET revoked = 1 WHERE token_hash = ?",
            (hash_token(token),),
        )
        response, body = self.client.json("GET", "/api/v1/auth/me", csrf=False, origin=False)
        self.assertEqual(response.status_code, 401)

    # --- item 5 ------------------------------------------------------------

    def test_csrf_and_origin_on_auth_and_library_mutations(self):
        self.client.register("erin", PASSWORD)
        self.client.login("erin", PASSWORD)

        # Safe GET does not require CSRF and does not mutate.
        before, _ = self.client.json("GET", "/api/v1/programs", csrf=False, origin=False)
        self.assertEqual(before.status_code, 200)

        for method, path, body in (
            ("POST", "/api/v1/auth/logout", {}),
            ("PUT", "/api/v1/auth/password",
             {"current_password": PASSWORD, "new_password": PASSWORD2}),
            ("POST", "/api/v1/programs", {"name": "p", "source": "1"}),
        ):
            response = self.client.request(method, path, body=body, csrf=False)
            self.assertEqual(response.status_code, 403, path)

        # Bad origin
        self.client.refresh_csrf()
        # Need a session CSRF after login for library; re-login for a fresh token.
        self.client.login("erin", PASSWORD)
        response = self.client.http.open(
            "/api/v1/programs",
            method="POST",
            data='{"name":"p","source":"1"}',
            headers={
                "Content-Type": "application/json",
                "Origin": "http://evil.example",
                "X-CSRF-Token": self.client.csrf,
            },
        )
        self.assertEqual(response.status_code, 403)

        # Register/login also require CSRF.
        fresh = ApiClient(self.app)
        response = fresh.request(
            "POST", "/api/v1/auth/register",
            body={"username": "x", "password": PASSWORD}, csrf=False,
        )
        self.assertEqual(response.status_code, 403)

    # --- item 9 ------------------------------------------------------------

    def test_login_throttling_is_bounded_not_permanent(self):
        self.config.auth_max_failures = 3
        self.client.register("throttle", PASSWORD)
        for _ in range(3):
            response, body = self.client.login("throttle", "wrong-password!!!!")
            self.assertEqual(response.status_code, 401)
        response, body = self.client.login("throttle", "wrong-password!!!!")
        self.assertEqual(response.status_code, 429)
        self.assertEqual(body["error"]["code"], "rate_limited")
        self.assertIn("retry_after", body["error"])
        # After the short lockout, login can succeed again (not permanent).
        time.sleep(body["error"]["retry_after"] + 0.2)
        response, body = self.client.login("throttle", PASSWORD)
        self.assertEqual(response.status_code, 200)


if __name__ == "__main__":
    unittest.main()
