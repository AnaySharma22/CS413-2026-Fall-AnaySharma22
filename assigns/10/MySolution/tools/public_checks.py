"""Run Assign10 bonus checks against the live public HTTPS origin.

Usage:
  .venv\\Scripts\\python tools\\public_checks.py
  .venv\\Scripts\\python tools\\public_checks.py --restart-studio
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time
import urllib.error
import urllib.request
from http.cookiejar import CookieJar
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
URL_FILE = ROOT / "deploy" / "public_url.txt"
PY = ROOT / ".venv" / "Scripts" / "python.exe"


class Client:
    def __init__(self, origin: str):
        self.origin = origin.rstrip("/")
        self.jar = CookieJar()
        self.opener = urllib.request.build_opener(
            urllib.request.HTTPCookieProcessor(self.jar)
        )
        self.csrf = None

    def request(self, method, path, body=None, csrf=True, origin=True, extra_headers=None):
        headers = {"Accept": "application/json"}
        data = None
        if body is not None:
            headers["Content-Type"] = "application/json"
            data = json.dumps(body).encode("utf-8")
        if origin:
            headers["Origin"] = self.origin
        if csrf and method in {"POST", "PUT", "PATCH", "DELETE"}:
            if self.csrf is None:
                self.refresh_csrf()
            headers["X-CSRF-Token"] = self.csrf
        if extra_headers:
            headers.update(extra_headers)
        req = urllib.request.Request(
            self.origin + path, data=data, headers=headers, method=method
        )
        try:
            with self.opener.open(req, timeout=60) as resp:
                raw = resp.read()
                payload = json.loads(raw.decode("utf-8")) if raw else None
                return resp.status, payload, dict(resp.headers)
        except urllib.error.HTTPError as exc:
            raw = exc.read()
            try:
                payload = json.loads(raw.decode("utf-8")) if raw else None
            except json.JSONDecodeError:
                payload = {"raw": raw.decode("utf-8", "replace")}
            return exc.code, payload, dict(exc.headers)

    def refresh_csrf(self):
        status, body, _ = self.request("GET", "/api/v1/auth/csrf", csrf=False)
        if status != 200:
            raise SystemExit(f"csrf bootstrap failed: {status} {body}")
        self.csrf = body["csrf_token"]
        return self.csrf


def expect(cond, message):
    if not cond:
        raise SystemExit("FAIL: " + message)
    print("OK:", message)


def restart_studio(origin: str) -> None:
    data_dir = (ROOT / "data").resolve()
    env = os.environ.copy()
    env.update(
        {
            "STUDIO_DATA_DIR": str(data_dir),
            "STUDIO_SECURE_COOKIES": "1",
            "STUDIO_APP_ORIGIN": origin,
            "STUDIO_ALLOWED_ORIGINS": origin,
            "STUDIO_LAMBDA_UPSTREAM": "http://127.0.0.1:8000/rpc",
            "STUDIO_TRUST_PROXY": "1",
        }
    )
    # Kill whatever owns :8001; public_deploy auto-respawns, else we start one.
    subprocess.run(
        [
            "powershell",
            "-NoProfile",
            "-Command",
            "Get-NetTCPConnection -LocalPort 8001 -ErrorAction SilentlyContinue | "
            "ForEach-Object { Stop-Process -Id $_.OwningProcess -Force -ErrorAction SilentlyContinue }",
        ],
        check=False,
    )
    time.sleep(2)
    py = str(PY if PY.is_file() else sys.executable)
    try:
        with urllib.request.urlopen(origin + "/api/v1/health", timeout=5) as resp:
            if resp.status == 200:
                return
    except Exception:
        pass
    subprocess.Popen(
        [py, str(ROOT / "serve.py"), "--host", "127.0.0.1", "--port", "8001"],
        cwd=str(ROOT),
        env=env,
    )
    for _ in range(40):
        try:
            with urllib.request.urlopen(origin + "/api/v1/health", timeout=5) as resp:
                if resp.status == 200:
                    return
        except Exception:
            time.sleep(0.5)
    raise SystemExit("studio did not come back after restart")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", default=None, help="public HTTPS origin")
    parser.add_argument(
        "--restart-studio",
        action="store_true",
        help="kill and wait for studio respawn; verify saved data remains",
    )
    args = parser.parse_args()
    origin = (args.url or URL_FILE.read_text(encoding="utf-8").strip()).rstrip("/")
    print("Public origin:", origin)

    # Pages over HTTPS
    for path in ("/", "/signin", "/register", "/studio"):
        req = urllib.request.Request(origin + path, method="GET")
        with urllib.request.urlopen(req, timeout=60) as resp:
            expect(resp.status == 200 and resp.url.startswith("https://"), f"GET {path} over HTTPS")

    # Unauthenticated API rejected
    anon = Client(origin)
    status, body, _ = anon.request("GET", "/api/v1/programs", csrf=False, origin=False)
    expect(status == 401 and body["error"]["code"] == "authentication_required", "unauthenticated list → 401")

    # Register + sign-in
    user_a = f"pub_{int(time.time()) % 10_000_000}"
    password = "correct horse battery"
    status, body, _ = anon.request(
        "POST", "/api/v1/auth/register", {"username": user_a, "password": password}
    )
    expect(status == 200 and body.get("status") == "ok", "registration over HTTPS")
    status, body, headers = anon.request(
        "POST", "/api/v1/auth/login", {"username": user_a, "password": password}
    )
    expect(status == 200 and "user" in body, "sign-in over HTTPS")
    set_cookie = headers.get("Set-Cookie") or headers.get("set-cookie") or ""
    expect("Secure" in set_cookie or "__Host-" in set_cookie, "Secure / __Host- session cookie")
    if body.get("csrf_token"):
        anon.csrf = body["csrf_token"]

    # Authenticated library operation
    status, body, _ = anon.request(
        "POST", "/api/v1/programs", {"name": "bonus-keep", "source": "1 + 1"}
    )
    expect(status == 201 and body["program"]["source"] == "1 + 1", "authenticated create program")
    program_id = body["program"]["id"]

    # Page reload: a fresh token fetched with the session cookie is session-bound.
    anon.csrf = None
    status, body, _ = anon.request("GET", "/api/v1/auth/csrf", csrf=False)
    expect(status == 200 and body.get("bound_to_session") is True, "reload gets session-bound CSRF")
    anon.csrf = body["csrf_token"]
    status, body, _ = anon.request("POST", "/api/v1/programs", {"name": "after-reload", "source": "2"})
    expect(status == 201, "save after page reload")

    # CSRF-invalid mutation rejected (same session cookie, forged token)
    status, body, _ = anon.request(
        "POST", "/api/v1/programs", {"name": "nope", "source": "2"},
        extra_headers={"X-CSRF-Token": "definitely-not-valid"},
    )
    expect(status == 403 and body["error"]["code"] == "csrf_failed", "invalid CSRF → 403")

    # Wrong Origin rejected even with a valid token
    status, body, _ = anon.request(
        "POST", "/api/v1/programs", {"name": "nope", "source": "2"},
        extra_headers={"Origin": "https://evil.example"},
    )
    expect(status == 403 and body["error"]["code"] == "csrf_failed", "foreign Origin → 403")

    # Real LAMBDA3 through the same-origin /rpc proxy
    for source, method, check, label in (
        ("let double = lam (x: sint) => x * 2 in double(21) end", "lambda.interpret",
         lambda b: b.get("result", {}).get("value") == "42", "value 42"),
        ("if then", "lambda.typecheck",
         lambda b: b.get("error", {}).get("code") == -32010, "syntax error -32010"),
        ("1 + true", "lambda.typecheck",
         lambda b: b.get("error", {}).get("code") == -32011, "type error -32011"),
    ):
        status, body, _ = anon.request(
            "POST", "/rpc",
            {"jsonrpc": "2.0", "method": method, "params": {"source": source}, "id": 1},
            csrf=False,
        )
        expect(status == 200 and check(body), f"LAMBDA3 over public /rpc: {label}")

    _, _, headers = anon.request("GET", "/api/v1/health", csrf=False, origin=False)
    expect("max-age" in headers.get("Strict-Transport-Security", ""), "HSTS header present")

    # Cross-account lookup → 404
    other = Client(origin)
    user_b = user_a + "_b"
    other.request("POST", "/api/v1/auth/register", {"username": user_b, "password": password})
    status, body, _ = other.request(
        "POST", "/api/v1/auth/login", {"username": user_b, "password": password}
    )
    expect(status == 200, "second account sign-in")
    if body.get("csrf_token"):
        other.csrf = body["csrf_token"]
    status, body, _ = other.request(
        "GET", f"/api/v1/programs/{program_id}", csrf=False, origin=False
    )
    expect(status == 404 and body["error"]["code"] == "record_not_found", "cross-account get → 404")

    if args.restart_studio:
        print("Restarting studio process behind the tunnel …")
        restart_studio(origin)
        again = Client(origin)
        status, body, _ = again.request(
            "POST", "/api/v1/auth/login", {"username": user_a, "password": password}
        )
        expect(status == 200, f"re-login after studio restart ({status} {body})")
        if body.get("csrf_token"):
            again.csrf = body["csrf_token"]
        status, body, _ = again.request(
            "GET", f"/api/v1/programs/{program_id}", csrf=False, origin=False
        )
        expect(
            status == 200 and body["program"]["source"] == "1 + 1",
            "saved program survives deployment restart",
        )

    print("\nAll requested public-deployment checks passed.")


if __name__ == "__main__":
    main()
