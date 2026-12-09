"""Launch a public HTTPS deployment via Cloudflare quick tunnel.

Starts Assign07 LAMBDA3 locally (not exposed), the studio with Secure cookies
and a same-origin /rpc proxy, then one cloudflared tunnel to the studio.

Usage (from assigns/10/MySolution):

  .venv\\Scripts\\python tools\\public_deploy.py

Leave this process running for the instructor review window. Ctrl+C stops
tunnels and local servers. The public URL is written to deploy/public_url.txt
and printed on stdout. A validated backup is taken at start and every six
hours into data/backups/ (latest twelve kept).
"""

from __future__ import annotations

import os
import re
import shutil
import signal
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DEPLOY_DIR = ROOT / "deploy"
URL_FILE = DEPLOY_DIR / "public_url.txt"
CLOUDFLARED = Path(r"C:\Program Files (x86)\cloudflared\cloudflared.exe")
PY = ROOT / ".venv" / "Scripts" / "python.exe"
URL_RE = re.compile(r"https://[a-zA-Z0-9.-]+\.trycloudflare\.com")
BACKUP_INTERVAL_SECONDS = 6 * 60 * 60
BACKUPS_KEPT = 12  # three days at one backup every six hours


def which_cloudflared() -> Path:
    found = shutil.which("cloudflared")
    if found:
        return Path(found)
    if CLOUDFLARED.is_file():
        return CLOUDFLARED
    raise SystemExit("cloudflared not found; install Cloudflare.cloudflared via winget")


def wait_for_url(proc: subprocess.Popen, timeout: float = 45.0) -> str:
    deadline = time.time() + timeout
    buf = ""
    while time.time() < deadline:
        line = proc.stderr.readline() if proc.stderr else ""
        if not line and proc.poll() is not None:
            break
        if not line:
            time.sleep(0.1)
            continue
        sys.stderr.write(line)
        sys.stderr.flush()
        buf += line
        match = URL_RE.search(buf)
        if match:
            return match.group(0).rstrip("/")
    raise SystemExit("timed out waiting for trycloudflare.com URL from cloudflared")


def main() -> None:
    # Unbuffered progress when stdout is piped.
    try:
        sys.stdout.reconfigure(line_buffering=True)
        sys.stderr.reconfigure(line_buffering=True)
    except Exception:
        pass

    DEPLOY_DIR.mkdir(parents=True, exist_ok=True)
    data_dir = (ROOT / "data").resolve()
    data_dir.mkdir(parents=True, exist_ok=True)
    (data_dir / "backups").mkdir(parents=True, exist_ok=True)

    py = str(PY if PY.is_file() else sys.executable)
    cloudflared = str(which_cloudflared())
    children: list[subprocess.Popen] = []
    prod_env: dict[str, str] | None = None
    studio_proc: subprocess.Popen | None = None

    def stop(_signum=None, _frame=None):
        for child in reversed(children):
            if child.poll() is None:
                child.terminate()
        for child in children:
            try:
                child.wait(timeout=5)
            except subprocess.TimeoutExpired:
                child.kill()
        raise SystemExit(0)

    signal.signal(signal.SIGINT, stop)
    signal.signal(signal.SIGTERM, stop)

    def start_studio(env: dict[str, str]) -> subprocess.Popen:
        proc = subprocess.Popen(
            [py, str(ROOT / "serve.py"), "--host", "127.0.0.1", "--port", "8001"],
            cwd=str(ROOT),
            env=env,
        )
        children.append(proc)
        return proc

    # 1) LAMBDA3 stays on loopback only.
    print("Starting LAMBDA3 on 127.0.0.1:8000 …")
    lambda_proc = subprocess.Popen(
        [py, str(ROOT / "serve_lambda.py"), "--host", "127.0.0.1", "--port", "8000"],
        cwd=str(ROOT),
    )
    children.append(lambda_proc)
    time.sleep(1.5)

    # 2) Bootstrap studio briefly so cloudflared has a target, capture public URL,
    #    then restart studio with Secure cookies + exact public origin.
    bootstrap_env = os.environ.copy()
    bootstrap_env.update(
        {
            "STUDIO_DATA_DIR": str(data_dir),
            "STUDIO_SECURE_COOKIES": "0",
            "STUDIO_APP_ORIGIN": "http://127.0.0.1:8001",
            "STUDIO_LAMBDA_UPSTREAM": "http://127.0.0.1:8000/rpc",
        }
    )
    print("Starting studio bootstrap on 127.0.0.1:8001 …", flush=True)
    studio_proc = start_studio(bootstrap_env)
    time.sleep(1.5)

    print("Starting Cloudflare quick tunnel …")
    tunnel = subprocess.Popen(
        [cloudflared, "tunnel", "--url", "http://127.0.0.1:8001", "--no-autoupdate"],
        cwd=str(ROOT),
        stderr=subprocess.PIPE,
        text=True,
        bufsize=1,
    )
    children.append(tunnel)
    public_url = wait_for_url(tunnel)
    URL_FILE.write_text(public_url + "\n", encoding="utf-8")
    print(f"\nPublic HTTPS origin: {public_url}")
    print(f"Wrote {URL_FILE}")

    # 3) Restart studio with production cookie/origin settings.
    print("Restarting studio with Secure cookies and public origin …", flush=True)
    assert studio_proc is not None
    studio_proc.terminate()
    try:
        studio_proc.wait(timeout=8)
    except subprocess.TimeoutExpired:
        studio_proc.kill()
        studio_proc.wait(timeout=5)
    if studio_proc in children:
        children.remove(studio_proc)

    prod_env = os.environ.copy()
    prod_env.update(
        {
            "STUDIO_DATA_DIR": str(data_dir),
            "STUDIO_SECURE_COOKIES": "1",
            "STUDIO_APP_ORIGIN": public_url,
            "STUDIO_ALLOWED_ORIGINS": public_url,
            "STUDIO_LAMBDA_UPSTREAM": "http://127.0.0.1:8000/rpc",
            # The studio listens on loopback only, so every request arrives via
            # cloudflared, which sets CF-Connecting-IP to the real client.
            "STUDIO_TRUST_PROXY": "1",
        }
    )
    studio_proc = start_studio(prod_env)
    time.sleep(1.5)

    print("\nDeployment ready.", flush=True)
    print(f"  Studio / API : {public_url}/", flush=True)
    print(f"  Sign in      : {public_url}/signin", flush=True)
    print(f"  Register     : {public_url}/register", flush=True)
    print(f"  Health       : {public_url}/api/v1/health", flush=True)
    print(f"  LAMBDA /rpc  : {public_url}/rpc  (proxied; Assign07 stays on loopback)", flush=True)
    print(f"  Database     : {data_dir / 'studio.db'}", flush=True)
    print("Keep this window open for the instructor review window. Ctrl+C to stop.\n", flush=True)

    backups_dir = data_dir / "backups"

    def scheduled_backup() -> None:
        result = subprocess.run(
            [py, str(ROOT / "tools" / "backup.py"), "backup"],
            cwd=str(ROOT), env=prod_env, capture_output=True, text=True,
        )
        print(f"scheduled backup: {(result.stdout or result.stderr).strip()}", flush=True)
        for old in sorted(backups_dir.glob("studio-*.db"))[:-BACKUPS_KEPT]:
            old.unlink(missing_ok=True)

    scheduled_backup()
    next_backup = time.time() + BACKUP_INTERVAL_SECONDS

    while True:
        assert prod_env is not None and studio_proc is not None
        if time.time() >= next_backup:
            scheduled_backup()
            next_backup = time.time() + BACKUP_INTERVAL_SECONDS
        if tunnel.poll() is not None:
            print(f"tunnel exited with {tunnel.returncode}; shutting down", flush=True)
            stop()
        if lambda_proc.poll() is not None:
            print(f"lambda exited with {lambda_proc.returncode}; shutting down", flush=True)
            stop()
        if studio_proc.poll() is not None:
            print("studio exited; restarting with the same public origin …", flush=True)
            if studio_proc in children:
                children.remove(studio_proc)
            studio_proc = start_studio(prod_env)
            time.sleep(1.0)
        time.sleep(1)


if __name__ == "__main__":
    main()
