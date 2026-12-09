# AI transcript

AI system: Cursor, in this repository.

I worked through Assignment 10 in pieces: the brief and contract, the SQLite
store and auth layer, the Flask routes and studio adapters, the tests for
items 1–11, and the documents. Each section is the part of the discussion that
changed the work, followed by what I kept. Assign07 LAMBDA3 and its TEST tree
stay untouched; `serve_lambda.py` only wraps CORS.

## 1. Reading the brief

**Me:** Assign10 is the final project. Due Sunday, December 13. Extend
Assign09 into a multi-user, password-authenticated studio with durable
storage. No Clerk. Grade is 70% explanation/presentation and 30%
implementation. Do the coding first, then slides, then a presentation script
like Assign06.

**Assistant:** Keep Assign09 REST semantics and the dual-port LAMBDA3 setup.
Add Argon2id, HttpOnly sessions, CSRF synchronizer tokens, per-account
ownership, SQLite WAL, backup/restore. Scaffold from Assign09 into
`assigns/10/MySolution/` and add `argon2-cffi`.

**What I kept:** that order (code → docs → slides/script), the layering plan,
and the decision to serve studio + API on one origin (`:8001`) with LAMBDA3 on
`:8000` via the CORS launcher.

## 2. Contract and OpenAPI

**Me:** `API.md` and `openapi.yaml` need auth routes, cookie/CSRF rules,
ownership, capacity per user, and the Assign09 library schemas with
authentication required. Examples for register/login, authenticated create,
401, CSRF failure, cross-account 404, and stale revision.

**Assistant:** Document idle 30m / absolute 12h, session hash storage, generic
registration acknowledgements, and link Assign07 `POST /rpc` as a separate
public service.

**What I kept:** `API.md` and a refreshed `schema/openapi.yaml` with session
cookie security, CSRF header parameters, and the new error codes.

## 3. Durable store and auth layer

**Me:** Replace the in-memory store with SQLite. Accounts, hashed sessions,
CSRF tokens, programs, collections, cases, snapshots. Foreign keys on.
Transactions around mutations. Backup API and restore with integrity check.

**Assistant:** Shared connection under an `RLock` so Windows tests do not leak
thread-local handles. Store only `SHA-256` of session tokens. Argon2id at
19 MiB / 2 / 1 with NFC passwords and a documented blocklist. Rate-limit by
account key and client key with temporary lockouts.

**Me:** On login, revoke the previous cookie for that browser so rotation is
real. On password change, revoke other sessions and rotate the current one.
Invalidate only the anonymous CSRF token used for login so other sessions’
tokens stay valid.

**What I kept:** `studio_db/db.py`, `store.py`, `service.py`,
`auth/{passwords,tokens,sessions,csrf,rate_limit,accounts}.py`,
`tools/backup.py`.

## 4. Flask routes and studio UI

**Me:** Wire register/login/logout/me/password and protect every library
route, including nested cases. Pages at `/`, `/signin`, `/register`,
`/studio`. Adapters: `auth.js` owns CSRF and auth status; `storage.js` sends
credentials and the CSRF header; `app.js` must keep unsaved edits when a
request returns 401.

**Assistant:** Never redirect API callers to HTML — JSON `401` only. Origin
check plus `X-CSRF-Token` on every unsafe method. `serve_lambda.py` stays for
browser CORS to Assign07.

**What I kept:** `studio_db/app.py`, `serve.py`, `serve_lambda.py`, and the
static adapters/pages/CSS.

## 5. Tests for items 1–11

**Me:** Expand beyond the first pass. Cover registration/duplicates/NFC/
password change; generic login failures and malformed verifiers; cookie
flags, rotation, expiry, logout, restart; secret non-disclosure; CSRF/Origin;
all library routes requiring auth; cross-account 404 and owner-bound cursors;
Assign09 semantics per account; bounded throttling; restart, fault-injected
rollback, backup/restore; authenticated LAMBDA3 run and unsaved-edit
preservation.

**Assistant:** Use short idle timeouts and `auth_max_failures=3` only in the
tests that need them. Keep default failure budgets high enough that
validation probes do not trip 429. Usernames must be at least three
characters. Always `db.close()` before temp-dir cleanup on Windows.

**What I kept:** `tests/support.py`, `test_auth.py`, `test_library.py`,
`test_durability.py`, `test_integration.py`. Twenty tests, all OK.

## 6. Documents and verify

**Me:** Finish `README.md`, `TESTING.md` mapped to items 1–11,
`EXPLANATION.md` for the presentation topics, and this transcript. Do not
commit until asked. Slides and the spoken script come after the coding work.

**Assistant:** Record the unittest command and observed 20/20 OK run (41 after
the audit in section 9). State
out-of-scope items clearly: no email verification, password reset, MFA, or
account-deletion API.

**What I kept:** those documents, with architecture diagram and recovery
commands in the README.

## 7. Slides and script

**Me:** Build the deck and talk script like Assign06. Check the rubric
weights and emphasize each part. Headings can be the exact marking lines when
that fits. LAMBDA3 is 23% — that block needs the most airtime.

**Assistant:** Eighteen slides, ~18 minutes. Agenda shows the weight table.
Section titles match: architecture 8.5%, auth/CSRF/ownership 12.5%, REST/
durability 10.5%, LAMBDA3 walkthrough 23% (six slides including the
source-to-result trace), integration/tests/limits 15.5%. The spoken script
is a separate Word/PDF (`presentation-script.docx` / `.pdf`), not PowerPoint
notes. Rebuild with `tools/build_slides.py` and `tools/build_script_doc.py`.

**What I kept:** `final-slides.pptx`, `presentation-script.docx` (and PDF),
`PRESENTATION.md`, and the builder scripts.

**Me:** Put the script in a separate Word/PDF file, not in the slide notes.

**What I kept:** cleared pptx notes; full cue script in the Word/PDF docs.

## 8. Recording rules and public-deploy bonus

**Me:** Presentation is Assign06-style (face on camera); length is “cover
everything he asked,” not a fixed minute cap. Also do the +20 public HTTPS
bonus.

**Assistant:** Cloudflare quick tunnel via `tools/public_deploy.py`: LAMBDA3
stays on loopback; studio gets `STUDIO_SECURE_COOKIES=1`, exact public origin,
and a same-origin `/rpc` proxy (`STUDIO_LAMBDA_UPSTREAM`). External checks in
`tools/public_checks.py` and `TESTING.md`.

**What I kept:** deploy launcher, `/rpc` proxy, client-config hint, README
public URL notes, and a green external check run including process restart.

## 9. Audit against the brief

**Me:** Verify correctness and make sure we meet every requirement in the
assignment.

**Assistant:** Re-read the brief line by line and tested the real behavior
instead of trusting the green suite. Found and fixed these:

- After a page reload, saving failed, because `/auth/csrf` only issued
  anonymous tokens. CSRF tokens are now bound to one session, and reload gets
  one for its session.
- Backups copied live session rows, so a restore could revive revoked
  sessions. Backups now drop session, CSRF, throttle, and snapshot tables, and
  restore signs everyone out.
- `signin.html?next=` was an open redirect.
- Re-authentication navigated away and lost drafts; it is now an inline form.
- `X-Forwarded-For` let a client pick its own throttle key.
- Oversized passwords were hashed before being rejected.
- Password change had no throttle.
- Lockouts did not escalate after they expired.
- Crash recovery was only shown by a rollback, not a real process kill.

Added tests for each: log scanning for secrets, a real `os._exit` crash, an
OpenAPI contract test, a Node end-to-end test that drives the real browser
modules, and a v1→v2 migration test. Measured Argon2 at 28.8 ms instead of the
old 80–200 ms estimate, re-ran Assign07 (67 + 15), and captured a real LAMBDA3
trace with `tools/lambda3_trace.py`.

**What I kept:** all fixes and tests (41 passing), the trace and benchmark
tools, and the backup CLI's `verify`/`restore` safety checks. I removed one
change (re-issuing CSRF twice at login) because it added nothing.

**Me:** Update the docs.

**What I kept:** rewritten `API.md`, `README.md`, `TESTING.md`, and
`EXPLANATION.md` using only measured numbers and real captured output, plus
updated slides and script. Public deployment results are marked pending until
the tunnel is relaunched.

## Review process

I checked each brief authentication, ownership, durability, and studio
requirement against a named test or a documented limitation. I did not treat
a green Assign09 suite as sufficient: every library route was re-checked for
session + ownership, and item 11 required a real LAMBDA3 integration path
plus evidence that unsaved editor state survives a 401.
