# PythonAnywhere public deploy (bonus)

Free account → `https://<username>.pythonanywhere.com` with HTTPS, persistent
SQLite under `/home/<username>/studio-data/`, and Assign07 LAMBDA3 mounted at
same-origin `POST /rpc` (`STUDIO_EMBED_LAMBDA=1` via `wsgi.py`).

## Setup

### 1. Account

Register a **Beginner (free)** account at
[pythonanywhere.com](https://www.pythonanywhere.com). The username appears in
the public URL.

### 2. Clone and virtualenv (Bash console)

```bash
git clone https://github.com/AnaySharma22/CS413-2026-Fall-AnaySharma22.git
cd ~/CS413-2026-Fall-AnaySharma22/assigns/10/MySolution
mkdir -p ~/studio-data/backups
mkvirtualenv -p python3.12 studio   # or: python3.12 -m venv ~/.virtualenvs/studio
workon studio                       # or: source ~/.virtualenvs/studio/bin/activate
pip install -r requirements.txt
```

Use whichever Python 3.12+ the host provides; match that version when creating
the web app.

### 3. Web app

Web → **Add a new web app** → **Manual configuration** → same Python version.

| Field | Value |
| --- | --- |
| Source code | `/home/<username>/CS413-2026-Fall-AnaySharma22/assigns/10/MySolution` |
| Working directory | same as source code |
| Virtualenv | `/home/<username>/.virtualenvs/studio` |

Open the **WSGI configuration file**, replace the defaults with:

```python
import sys
path = "/home/<username>/CS413-2026-Fall-AnaySharma22/assigns/10/MySolution"
if path not in sys.path:
    sys.path.insert(0, path)

import os
os.environ["STUDIO_PA_USER"] = "<username>"

from wsgi import application  # noqa: F401
```

Replace `<username>` everywhere, then **Reload**.

### 4. Backup / restore

Scheduled Tasks are paid on free accounts. When you want a scrubbed backup:

```bash
cd ~/CS413-2026-Fall-AnaySharma22/assigns/10/MySolution
export STUDIO_DATA_DIR=/home/<username>/studio-data
~/.virtualenvs/studio/bin/python tools/backup.py backup
```

Restore uses the same tool against that data directory (`verify` / `restore`).
The live database is already on PythonAnywhere persistent disk.

### 5. Smoke check

- `https://<username>.pythonanywhere.com/`
- `https://<username>.pythonanywhere.com/register`
- `https://<username>.pythonanywhere.com/api/v1/health`

Then register, sign in, save a program, and run a collection (uses `/rpc`).

Free web apps idle after long inactivity; use Reload / extend on the Web tab
during the review window.

## What the code does here

- `wsgi.py` — production entry: Secure cookies, trust proxy, embed LAMBDA3,
  data dir under `/home/<user>/studio-data`
- `STUDIO_EMBED_LAMBDA=1` — Assign07 JSON-RPC at `POST /rpc` in the same process
  (free tier cannot keep a second always-on server)
- Backups scrub sessions via the shared `tools/backup.py`

## Limits

- ~100 CPU-seconds/day on free; Argon2 + LAMBDA3 workers count against it
- 512 MiB disk; prune old backups under `studio-data/backups/` as needed
- One web worker; fine for course reviewers, not heavy traffic
