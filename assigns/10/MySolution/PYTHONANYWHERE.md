# PythonAnywhere public deploy (bonus)

Free account → `https://<username>.pythonanywhere.com` with HTTPS, persistent
SQLite under `/home/<username>/studio-data/`, and Assign07 LAMBDA3 mounted at
same-origin `POST /rpc` (`STUDIO_EMBED_LAMBDA=1`).

Create the account **before 2026-01-15** if you want the free daily scheduled
task (grandfathered on older free accounts).

## What you do (about 10 minutes)

### 1. Create the account

1. Open [https://www.pythonanywhere.com](https://www.pythonanywhere.com) and
   register a **Beginner (free)** account.
2. Pick a username you are fine publishing (it appears in the URL).
3. Tell me the username when it is ready — or continue with the steps below.

### 2. Bootstrap in a Bash console

Consoles → **Bash**, then:

```bash
git clone https://github.com/AnaySharma22/CS413-2026-Fall-AnaySharma22.git
bash ~/CS413-2026-Fall-AnaySharma22/assigns/10/MySolution/tools/pa_bootstrap.sh
```

That clones/pulls the repo, creates virtualenv `studio`, installs
`requirements.txt`, creates `~/studio-data`, and smoke-imports `wsgi.py`.

### 3. Web app

Web → **Add a new web app** → **Manual configuration** → pick the **same
Python version** the bootstrap used (printed in the console).

On the Web tab set:

| Field | Value |
| --- | --- |
| Source code | `/home/<username>/CS413-2026-Fall-AnaySharma22/assigns/10/MySolution` |
| Working directory | same as source code |
| Virtualenv | `/home/<username>/.virtualenvs/studio` |

Open the **WSGI configuration file** link. Delete the default contents and put:

```python
import sys
path = "/home/<username>/CS413-2026-Fall-AnaySharma22/assigns/10/MySolution"
if path not in sys.path:
    sys.path.insert(0, path)

# Optional but explicit:
import os
os.environ["STUDIO_PA_USER"] = "<username>"

from wsgi import application  # noqa: F401
```

Replace `<username>` with your PythonAnywhere username in every place.

Click **Reload**.

### 4. Daily backup

**If** the Tasks tab lets you add a daily job (free accounts created before
2026-01-15):

```text
/home/<username>/.virtualenvs/studio/bin/python /home/<username>/CS413-2026-Fall-AnaySharma22/assigns/10/MySolution/tools/pa_daily_backup.py
```

Otherwise use [cron-job.org](https://cron-job.org) once a day against a tiny
authenticated backup route is *not* set up — prefer the Tasks tab, or run the
script by hand from a Bash console during the review week.

### 5. Smoke check

Open:

- `https://<username>.pythonanywhere.com/`
- `https://<username>.pythonanywhere.com/register`
- `https://<username>.pythonanywhere.com/api/v1/health`

Then register, sign in, save a program, and run a collection (uses `/rpc`).

Free web apps go idle after ~3 months of no visits and need an occasional
Reload / extend on the Web tab during the instructor review window.

## What the code does here

- `wsgi.py` — production entry: Secure cookies, trust proxy, embed LAMBDA3,
  data dir under `/home/<user>/studio-data`
- `STUDIO_EMBED_LAMBDA=1` — Assign07 JSON-RPC served at `POST /rpc` in the same
  process (free tier cannot keep a second always-on server)
- Backups scrub sessions (same as local `tools/backup.py`)

## Limits to expect

- ~100 CPU-seconds/day on free; Argon2 + LAMBDA3 workers count against it
- 512 MiB disk; keep backups pruned (`pa_daily_backup.py` keeps 14)
- One web worker; fine for course reviewers, not for heavy traffic
