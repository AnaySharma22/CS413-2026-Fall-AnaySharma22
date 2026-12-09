"""WSGI entry for PythonAnywhere (and any other WSGI host).

Do not call app.run() here. The host imports `application`.

Expected layout on the server (after cloning the course repo):

  /home/<user>/CS413-2026-Fall-AnaySharma22/assigns/10/MySolution/wsgi.py

Environment (set by this file when STUDIO_PA_USER is present, or set in the
PythonAnywhere Web tab):

  STUDIO_SECURE_COOKIES=1
  STUDIO_TRUST_PROXY=1
  STUDIO_EMBED_LAMBDA=1
  STUDIO_APP_ORIGIN=https://<user>.pythonanywhere.com
  STUDIO_DATA_DIR=/home/<user>/studio-data
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
REPO_ROOT = ROOT.parents[2]  # …/CS413-2026-Fall-AnaySharma22
ASSIGN07 = REPO_ROOT / "assigns" / "07" / "MySolution"

sys.path.insert(0, str(ROOT))
if ASSIGN07.is_dir():
    sys.path.insert(0, str(ASSIGN07))
os.chdir(ROOT)

# Prefer an explicit username env; otherwise derive from $HOME on PythonAnywhere.
_user = (
    os.environ.get("STUDIO_PA_USER")
    or os.environ.get("USER")
    or os.environ.get("LOGNAME")
    or ""
).strip()
if _user and "STUDIO_APP_ORIGIN" not in os.environ:
    origin = f"https://{_user}.pythonanywhere.com"
    os.environ.setdefault("STUDIO_APP_ORIGIN", origin)
    os.environ.setdefault("STUDIO_ALLOWED_ORIGINS", origin)

os.environ.setdefault("STUDIO_SECURE_COOKIES", "1")
os.environ.setdefault("STUDIO_TRUST_PROXY", "1")
os.environ.setdefault("STUDIO_EMBED_LAMBDA", "1")
if _user:
    os.environ.setdefault("STUDIO_DATA_DIR", f"/home/{_user}/studio-data")
else:
    os.environ.setdefault("STUDIO_DATA_DIR", str(ROOT / "data"))

from studio_db import AppConfig, create_app  # noqa: E402

_config = AppConfig.from_environ()
_config.data_dir.mkdir(parents=True, exist_ok=True)
_config.backup_dir.mkdir(parents=True, exist_ok=True)

application = create_app(_config)
