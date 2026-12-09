# PythonAnywhere deploy (bonus)

This is how the public site is set up. Free account, HTTPS at
`https://<username>.pythonanywhere.com`, SQLite under
`/home/<username>/studio-data/`, and LAMBDA3 on same-origin `POST /rpc`
(`STUDIO_EMBED_LAMBDA=1` from `wsgi.py`).

## 1. Account

Sign up for a beginner (free) account at
[pythonanywhere.com](https://www.pythonanywhere.com). The username is part of
the URL.

## 2. Clone and venv

In a Bash console:

```bash
git clone https://github.com/AnaySharma22/CS413-2026-Fall-AnaySharma22.git
cd ~/CS413-2026-Fall-AnaySharma22/assigns/10/MySolution
mkdir -p ~/studio-data/backups
mkvirtualenv -p python3.12 studio   # or: python3.12 -m venv ~/.virtualenvs/studio
workon studio                       # or: source ~/.virtualenvs/studio/bin/activate
pip install -r requirements.txt
```

Use whatever Python 3.12+ the host has, and pick that same version for the web
app.

## 3. Web app

Web → Add a new web app → Manual configuration → same Python version.

| Field | Value |
| --- | --- |
| Source code | `/home/<username>/CS413-2026-Fall-AnaySharma22/assigns/10/MySolution` |
| Working directory | same as source code |
| Virtualenv | `/home/<username>/.virtualenvs/studio` |

In the WSGI config file, replace the default with:

```python
import sys
path = "/home/<username>/CS413-2026-Fall-AnaySharma22/assigns/10/MySolution"
if path not in sys.path:
    sys.path.insert(0, path)

import os
os.environ["STUDIO_PA_USER"] = "<username>"

from wsgi import application  # noqa: F401
```

Put your username in for `<username>`, then hit Reload.

## 4. Backups

Scheduled Tasks are paid on free accounts, so backups are manual:

```bash
cd ~/CS413-2026-Fall-AnaySharma22/assigns/10/MySolution
export STUDIO_DATA_DIR=/home/<username>/studio-data
~/.virtualenvs/studio/bin/python tools/backup.py backup
```

`verify` / `restore` use the same tool and the same `STUDIO_DATA_DIR`. The live
DB already lives on PythonAnywhere’s disk.

## 5. Quick check

Open `/`, `/register`, and `/api/v1/health` on the public URL. Register, sign
in, save something, and run a collection (that hits `/rpc`).

Free apps go idle if nobody visits for a while — Reload / extend on the Web
tab if that happens during grading.

## Notes

`wsgi.py` turns on Secure cookies, proxy trust, and in-process LAMBDA3, and
points data at `/home/<user>/studio-data`. Free tier can’t keep a second
always-on process, which is why `/rpc` is embedded. Backups use the same
`tools/backup.py` as local (sessions get scrubbed).

Expect ~100 CPU-seconds/day, 512 MiB disk, and one worker. Fine for a few
reviewers; not meant for real traffic.
