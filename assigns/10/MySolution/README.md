# Assignment 10: password-authenticated, crash-resilient LAMBDA-studio

Final project. Extends the Assign09 LAMBDA-studio library into a multi-user
application with application-managed accounts (no Clerk or other identity
provider), Argon2id password verifiers, HttpOnly cookie sessions, CSRF
protection, per-account authorization, and a durable SQLite store. Collection
runs still execute through the real Assign07 LAMBDA3 JSON-RPC service.

Due Sunday, December 13, 2026. The written design report is `EXPLANATION.md`;
the API contract is `API.md` and `schema/openapi.yaml`; test evidence is
`TESTING.md`.

## Setup

Requirements: Python 3.12+ (developed on 3.14.0, Windows 11). Node.js 20+ is
optional; without it, the browser-module test skips itself.

From `assigns/10/MySolution`:

```text
python -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt
```

The studio uses Assign07 from the same repository: `serve_lambda.py` imports
`assigns/07/MySolution/lambda_rpc`, which loads the provided
`assigns/07/LAMBDA3/lambda3.py` unchanged. Keep the repository layout intact.

## Run

Two terminals, both from `assigns/10`:

```text
MySolution\.venv\Scripts\python MySolution\serve.py
MySolution\.venv\Scripts\python MySolution\serve_lambda.py
```

| What | URL / path |
| --- | --- |
| Home | `http://127.0.0.1:8001/` |
| Register / sign in | `http://127.0.0.1:8001/register`, `/signin` |
| Studio | `http://127.0.0.1:8001/studio` |
| REST API | `http://127.0.0.1:8001/api/v1` (`/health` is public) |
| LAMBDA3 JSON-RPC | `http://127.0.0.1:8000/rpc` (separate service) |
| Database | `MySolution/data/studio.db` (created on first start; WAL files next to it) |
| Backups | `MySolution/data/backups/` |

Demo flow: register an account (for example `demo_user`, any ≥15-character
passphrase not on the blocklist), sign in, save a program, create a
collection, add a value case and an error case, then press **Run collection**.

## Test

From `assigns/10`:

```text
MySolution\.venv\Scripts\python -m unittest discover -s MySolution/tests -v
```

41 tests; see `TESTING.md` for the mapping to brief items 1–11 and the
observed results. Tests use isolated temporary databases and generated test
accounts; no credentials are stored in the repository.

## Tools

From `assigns/10/MySolution`:

| Command | Purpose |
| --- | --- |
| `.venv\Scripts\python tools\backup.py backup` | Online backup to `data/backups/studio-<UTC>.db`, then validate it |
| `.venv\Scripts\python tools\backup.py verify <file>` | Validate a backup without changing anything |
| `.venv\Scripts\python tools\backup.py integrity` | `PRAGMA integrity_check` on the live database |
| `.venv\Scripts\python tools\backup.py restore <file>` | Validate, keep a pre-restore copy, then replace the live database (service stopped) |
| `.venv\Scripts\python tools\bench_argon2.py` | Measure Argon2id hash/verify time for the configured work factor |
| `.venv\Scripts\python tools\lambda3_trace.py ["source"]` | Trace a LAMBDA program through scan, parse, type check, evaluate, compile, and JSON-RPC |
| `.venv\Scripts\python tools\public_deploy.py` | Public HTTPS deployment (bonus, below) |
| `.venv\Scripts\python tools\public_checks.py --restart-studio` | External checks against the public URL |

## Environment

No secrets are needed or read. Defaults are for loopback development.

| Variable | Default | Meaning |
| --- | --- | --- |
| `STUDIO_DATA_DIR` | `data` (under `MySolution` via `serve.py`) | Directory for the database and backups |
| `STUDIO_DATABASE` | `<data>/studio.db` | Database path override |
| `STUDIO_BACKUP_DIR` | `<data>/backups` | Backup directory override |
| `STUDIO_APP_ORIGIN` | `http://127.0.0.1:8001` | Canonical origin; checked against `Origin` |
| `STUDIO_ALLOWED_ORIGINS` | — | Extra exact origins, comma-separated (no wildcards) |
| `STUDIO_SECURE_COOKIES` | off | `1` adds `Secure`, uses the `__Host-studio_session` name, and sends HSTS. Required for any non-loopback deployment. |
| `STUDIO_TRUST_PROXY` | off | `1` keys throttling by `CF-Connecting-IP`/`X-Forwarded-For`. Only behind a proxy that overwrites those headers. |
| `STUDIO_LAMBDA_UPSTREAM` | — | e.g. `http://127.0.0.1:8000/rpc`: the studio proxies same-origin `POST /rpc` there |

**Loopback-only HTTP exception.** Local development runs over plain HTTP on
`127.0.0.1`, so the cookie is `studio_session` without `Secure` (a browser
would not send a `Secure` cookie over HTTP). This exception is limited to
loopback; the public deployment always sets `STUDIO_SECURE_COOKIES=1`.

Security parameters live in `studio_db/config.py`: Argon2id 19 MiB / time 2 /
parallelism 1; session idle 30 minutes, absolute 12 hours; CSRF token lifetime
2 hours; throttling after 5 failures in 15 minutes, delays 1 s doubling to 30 s.

## Account and password policy

- **Username:** trimmed; 3–32 ASCII letters, digits, `_`, `-`; starts with a
  letter or digit; unique case-insensitively. It is a handle only. Ownership
  uses an immutable random account ID.
- **Password:** 15–256 Unicode code points after NFC normalization; spaces and
  any Unicode allowed; no composition rules; a blocklist of common and
  context-specific passwords is rejected with a message; paste and password
  managers work.
- **Hashing:** Argon2id (`argon2-cffi`) at 19 MiB, 2 iterations, 1 lane,
  measured at ~29 ms per hash on the development machine. Parameters are
  stored in each verifier and upgraded on login if the configuration changes.
- **Generic responses:** registration always returns the same
  acknowledgement, whether or not the username was taken. Sign-in failures
  are the same for an unknown user and a wrong password.
- **Throttling:** registration, sign-in, and password change count failures
  per account key and per client key. Lockouts are temporary (at most 30 s each).
- **Sessions:** 256-bit opaque token in an HttpOnly, `SameSite=Lax`, `Path=/`
  cookie; only its SHA-256 is stored. Idle 30 minutes, absolute 12 hours.
  Sessions are durable and survive a restart until they expire; sign-in and
  password change rotate them; sign-out revokes them; password change revokes
  all other sessions.
- **CSRF:** `X-CSRF-Token` on every unsafe request plus an exact `Origin` check.
  Tokens are anonymous for register/login and bound to one session afterwards.

## Backup, restore, and recovery

Backups are online (SQLite backup API) and land in `data/backups/`, outside the
live database file. Each backup has its session, CSRF, throttle, and cursor
snapshot rows stripped and is then validated. Backups still contain accounts and
password verifiers, so treat the directory as sensitive.

**Restore a backup**

1. Stop `serve.py` (Ctrl+C).
2. `tools\backup.py verify data\backups\<file>.db`
3. `tools\backup.py restore data\backups\<file>.db`. The current database is
   first saved as `data/backups/pre-restore-<UTC>.db`.
4. Start `serve.py` again. Every user must sign in again, because restored
   databases contain no sessions.

**After a crash or power loss**

1. Start `serve.py`. SQLite replays committed WAL transactions and discards
   any incomplete one, so the store holds the last committed state.
2. Run `tools\backup.py integrity`; it should print `ok`.
3. If it does not, stop the service and restore the newest backup that
   passes `verify` (steps above).

**Schema changes** are applied automatically on open (`Database.migrate`,
version in `meta.schema_version`; currently 2).

## Architecture

```text
 Browser (same origin)
 ┌───────────────────────────────────────────────────────────────────────┐
 │ register.html / signin.html  ── forms (username + password)           │
 │ studio.html + app.js         ── programs, collections, cases, Run;    │
 │                                 inline re-sign-in keeps unsaved edits │
 │   auth.js    auth adapter: CSRF token in memory, register/login/      │
 │              logout/me/password (never sees the HttpOnly cookie)      │
 │   storage.js storage adapter: REST calls + If-Match + X-CSRF-Token;   │
 │              runCollection() snapshots cases and calls LAMBDA3        │
 └───────────────┬───────────────────────────────────────┬───────────────┘
                 │ HTTPS/HTTP, cookie sent automatically  │ JSON-RPC POST /rpc
                 v                                        v
 Flask app  studio_db/app.py  (:8001)              Assign07 LAMBDA3 (:8000)
 ┌──────────────────────────────────────────┐      serve_lambda.py
 │ HTTP layer: routes, JSON errors, headers │      lambda_rpc → worker
 │   Origin check ─┐                        │      process → lambda3.py
 │   session check ┼─ auth layer            │      (no database access)
 │   CSRF check  ──┘  studio_db/auth/       │
 │     accounts.py   register/login/change  │      Public deploy: the studio
 │     passwords.py  NFC, policy, Argon2id  │      proxies same-origin /rpc to
 │                   verifier (argon2-cffi) │      loopback :8000
 │     sessions.py   token hash, expiry     │
 │     csrf.py       session-bound tokens   │
 │     rate_limit.py account + client keys  │
 │ library layer: service.py (Assign09      │
 │   validation, owner = session account)   │
 │ storage adapter: store.py (SQL, revisions│
 │   snapshots, capacity; owner_id on every │
 │   query)                                 │
 └───────────────────┬──────────────────────┘
                     v
 SQLite  data/studio.db  (WAL, synchronous=FULL, foreign keys)
   accounts (verifiers) · sessions (hashes) · csrf_contexts (hashes)
   auth_attempts · programs · collections · cases · list_snapshots · meta
   └── per-user store: every library row carries owner_id
```

## Bonus: public HTTPS deployment

Reachable from outside the local network through a **Cloudflare quick
tunnel**.

```text
.venv\Scripts\python tools\public_deploy.py
```

Requires `cloudflared` (`winget install Cloudflare.cloudflared`). The launcher:

1. Starts LAMBDA3 on loopback `127.0.0.1:8000` (not exposed).
2. Starts the studio on loopback `127.0.0.1:8001` and opens one tunnel to it.
   Only the studio's port is published; there is no debug server or reloader.
3. Restarts the studio with `STUDIO_SECURE_COOKIES=1`, `STUDIO_APP_ORIGIN` and
   `STUDIO_ALLOWED_ORIGINS` set to the exact HTTPS URL, `STUDIO_TRUST_PROXY=1`,
   and `STUDIO_LAMBDA_UPSTREAM`, so browsers call same-origin `/rpc`.
4. Restarts the studio automatically if it exits, and takes a validated backup
   at start and every six hours.

**Public URL:** `https://<current tunnel>.trycloudflare.com`. The live value is
written to `deploy/public_url.txt` on each launch. Quick-tunnel hostnames change
on every launch, so check the file after a restart.

| Item | Production behavior |
| --- | --- |
| Transport | HTTPS terminated by Cloudflare; HSTS sent |
| Cookie | `__Host-studio_session; Secure; HttpOnly; SameSite=Lax; Path=/`, no `Domain` |
| Auth controls | Same code paths as local: Argon2id verify, server-side sessions, session-bound CSRF + exact Origin, throttling by real client IP, per-account ownership |
| Durable database | `MySolution/data/studio.db` on the host's disk; survives studio restarts and redeploys (gitignored) |
| Backup schedule | Automatic at launch and every 6 hours into `data/backups/`, latest 12 kept; manual `tools\backup.py backup` any time |
| Restore | As above: stop `public_deploy.py`, `verify`, `restore`, relaunch |
| Availability | Only while the host laptop is on and `public_deploy.py` runs; best-effort, no SLA; quick tunnels have no uptime guarantee |
| Secrets | None in the repository, client bundles, URLs, or logs; `data/` and `deploy/` are gitignored and backups are never published |
| Registration | Open self-registration for course reviewers. It is rate-limited, with no email verification. |

Safe account creation for reviewers: open `/register`, pick a new username and
a passphrase of at least 15 characters that you do not use anywhere else, then
sign in at `/signin`. Do not post passwords in issues, chat, or the write-up.
External-network checks are recorded in `TESTING.md`.

## Presentation

Recording follows Assign06 rules: face visible, readable slides, audible
narration, covering every rubric topic. Slides: `final-slides.pptx` / `.pdf`
(see `PRESENTATION.md`).

- Recording: [CS413 Final Project Presentation (Google Drive)](https://drive.google.com/file/d/10rq5zWPC0NYy4fpTKCq8taFo4cxZATcm/view?usp=sharing).
  23 minutes 29 seconds, presenter's webcam in the lower-right corner.
  Anyone with the link can view it without requesting access.

## Documents

| File | Contents |
| --- | --- |
| `API.md` | Full REST + auth contract, limits, cursor scope, examples, errors |
| `schema/openapi.yaml` | OpenAPI 3.1 (checked against the code by `tests/test_contract.py`) |
| `TESTING.md` | Brief items → tests → observed results; public-deployment checks |
| `EXPLANATION.md` | Design report, including the LAMBDA3 source-to-result trace |
| `PRESENTATION.md` | Recording checklist and rubric coverage |
| `AI-TRANSCRIPT.md` | AI assistance record |

Rebuild the deck and script with `tools/build_slides.py` and
`tools/build_script_doc.py` (requires `python-pptx` and `python-docx`).

## Limitations

- No email verification, password reset, account recovery, MFA, social
  login, or account deletion. This classroom account system provides no
  identity proofing and no production-grade recovery.
- Single process, single SQLite file, single host. Throttle state is
  per-process database rows. Users behind one NAT share a client key and can
  briefly slow each other down (at most 30 s).
- Backups contain password verifiers; access to `data/backups/` must be
  restricted. Backups are local to the host, not off-site.
- The public deployment is a laptop behind a quick tunnel, not production
  operations: no monitoring, alerting, or off-site backups.
