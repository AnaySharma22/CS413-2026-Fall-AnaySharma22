# AI transcript

I used Cursor while working on Assignment 10 in this repo.

I went through it in pieces: reading the brief, writing the SQLite + auth
layer, wiring Flask and the studio pages, expanding the tests, then the
write-ups and slides. Assign07’s `lambda3.py` and its TEST tree were left
alone; `serve_lambda.py` only adds CORS for the studio origin.

## Brief / plan

I asked for a plan that matched the brief (no Clerk, durable store, 70/30
grade split). We kept Assign09’s REST behavior and the two-process local
setup (studio `:8001`, LAMBDA3 `:8000`), and put Argon2id, cookie sessions,
CSRF, and per-account ownership on top.

## Contract

`API.md` and `openapi.yaml` were extended for auth routes, cookie/CSRF rules,
and per-user capacity. Examples cover register/login, 401, bad CSRF,
cross-account 404, and stale revisions. `POST /rpc` stays documented as the
separate Assign07 service.

## Store and auth

Replaced the in-memory store with SQLite (accounts, session hashes, CSRF,
library tables, foreign keys, transactions). Passwords are Argon2id at
19 MiB / t=2 / p=1 after NFC. Sessions store SHA-256 of the cookie only.
Throttling is per account key and client key with short lockouts.

Fixes I asked for along the way: rotate the old cookie on login, revoke other
sessions on password change, and only drop the anonymous CSRF token used for
login so other tabs aren’t wiped.

Code that stayed: `studio_db/db.py`, `store.py`, `service.py`, the
`studio_db/auth/` modules, and `tools/backup.py`.

## Routes and UI

Register/login/logout/me/password are wired; every library route needs a
session. Pages are `/`, `/signin`, `/register`, `/studio`. `auth.js` holds the
CSRF token in memory; `storage.js` sends the cookie + CSRF header; `app.js`
keeps drafts when a save returns 401. API callers get JSON 401, not an HTML
redirect.

## Tests

Grew the suite to cover brief items 1–11 (auth, ownership, throttling,
durability, real LAMBDA3, unsaved edits). Test helpers shorten idle timeouts
or failure budgets only where needed. On Windows, connections are closed
before temp dirs are deleted.

After an audit against the brief we found and fixed more issues (session-bound
CSRF after reload, scrubbing sessions from backups, open redirect on
`?next=`, inline re-auth instead of navigating away, forged
`X-Forwarded-For`, hashing oversized passwords, password-change throttle,
escalating lockouts, and a real process-kill crash test). That brought the
suite to 41 tests. Also added log scanning, OpenAPI contract checks, a Node
flow that drives the real `auth.js`/`storage.js`, and a v1→v2 migration test.
Argon2 timed at about 29 ms with `tools/bench_argon2.py`; LAMBDA3 traces came
from `tools/lambda3_trace.py`.

## Docs, slides, recording, bonus

README / TESTING / EXPLANATION were rewritten against measured numbers and
real traces. Slides are `final-slides.pptx` / `.pdf` (Assign06-style
recording with webcam). The spoken cue sheet stayed on my machine and is not
in the submission.

Public HTTPS bonus is on PythonAnywhere (`wsgi.py`, notes in
`PYTHONANYWHERE.md`, URL in the README). Checks from outside the host,
including a phone on cellular, are in `TESTING.md`.

## Review

I checked each brief auth/ownership/durability/studio requirement against a
named test or a stated limitation. A green Assign09 suite alone was not
treated as enough — library routes were re-checked for session + ownership,
and item 11 needed a real LAMBDA3 path plus proof that drafts survive a 401.
