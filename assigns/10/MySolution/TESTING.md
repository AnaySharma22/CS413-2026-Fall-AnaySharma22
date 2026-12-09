# Testing notes for Assignment 10

## Command

From `assigns/10`:

```text
MySolution\.venv\Scripts\python -m unittest discover -s MySolution/tests -v
```

## Observed result

**41 tests, all OK**, in 14.8 s on December 7, 2026 (Windows 11, Python 3.14.0,
Flask 3.1.3, argon2-cffi 25.1.0, Node v24.12.0). The run also passed with
`-W error::ResourceWarning`, so no file, socket, or database handle is leaked.
Every test was run; none are skipped on this machine. Without Node,
`LiveStudioFlowTests` skips itself and the other 40 still run.

## Test strategy and layers

| Layer | What runs | Files |
| --- | --- | --- |
| HTTP + auth | Flask test client against a fresh SQLite file per test; real Argon2id, real sessions and CSRF | `test_auth.py`, `test_hardening.py` |
| Authorization + Assign09 semantics | Two real accounts per test; every library route | `test_library.py` |
| Contract | Every Flask route ↔ `schema/openapi.yaml`; real responses validated with JSON Schema | `test_contract.py` |
| Persistence + recovery | Reopen the database, kill a real process mid-transaction, back up and restore | `test_durability.py`, `test_hardening.py` |
| Logs | Real `werkzeug` server with access logging captured during a full auth flow | `test_hardening.py` |
| End to end | Live studio server + live Assign07 LAMBDA3 server on local ports, driven by the real browser modules `static/auth.js` and `static/storage.js` under Node | `test_integration.py`, `studio_flow.mjs` |

Nothing in the successful paths is mocked. Password verification is real
Argon2id, sessions and CSRF are the production code, and LAMBDA3 runs in its
real worker process.

## Brief items → tests

| # | Requirement | Tests | Result |
| --- | --- | --- | --- |
| 1 | Registration validation, duplicate usernames, length/blocklist, NFC normalization, password change | `test_registration_validation_and_duplicates`, `test_password_nfc_normalization_and_change` | OK |
| 2 | Correct password succeeds; wrong password and unknown user give identical errors; malformed verifier fails closed; oversized input does no hashing | `test_login_success_and_generic_failures`, `test_malformed_verifier_fails_closed`, `test_oversized_login_password_skips_argon2` | OK |
| 3 | Cookie flags, rotation at sign-in, expiry, logout and password-change revocation, restart behavior | `test_session_cookie_flags_rotation_logout_and_restart`, `test_session_expiry_enforced`, `test_sessions_survive_restart_until_expiry`, `test_password_change_and_logout_retire_tokens`, live flow step "save with revoked session" | OK |
| 4 | Missing/malformed/expired/revoked sessions rejected; no password, verifier, session ID, or CSRF token in responses **or logs** | `test_missing_malformed_revoked_sessions_and_no_secret_leak`, `test_session_expiry_enforced`, `test_full_auth_flow_logs_no_secrets` | OK |
| 5 | CSRF + Origin on register, login, logout, password change, and library mutations; safe reads do not mutate; tokens bound to one session | `test_csrf_and_origin_on_auth_and_library_mutations`, `test_page_reload_gets_session_bound_token`, `test_anonymous_token_cannot_authorize_mutation`, `test_token_from_another_session_is_rejected`, `test_login_while_signed_in_uses_session_token`, `test_security_headers` | OK |
| 6 | Every library route, including nested case routes, requires authentication | `test_all_library_routes_require_authentication` (all 13 route/method pairs → 401) | OK |
| 7 | No cross-account list/get/update/delete/inference; cursors isolated | `test_cross_account_isolation_and_cursors` (9 routes → 404, empty list, replayed cursor → 400), live flow `crossAccountRead` | OK |
| 8 | Assign09 validation, duplicates, revisions, stale conflicts, pagination, atomicity, case snapshots per account | `test_assign09_semantics_per_account`, `test_concurrent_updates_and_pagination_snapshot`, `test_library_responses_validate_against_openapi` | OK |
| 9 | Throttling enforced, never permanent, not bypassable with forged headers | `test_login_throttling_is_bounded_not_permanent`, `test_lockout_delay_escalates_within_window`, `test_password_change_is_throttled`, `test_forwarded_headers_ignored_unless_trusted`, `test_trusted_proxy_keys_by_real_client` | OK |
| 10 | Restart survival; interrupted transactions leave consistent data; backup/restore/integrity; no sessions in backups | `test_data_and_accounts_survive_reopen`, `test_killed_process_keeps_committed_and_drops_uncommitted`, `test_interrupted_transaction_leaves_consistent_state`, `test_backup_restore_and_integrity`, `test_backup_has_no_session_material_and_restore_revokes`, `test_bad_backup_is_rejected_and_live_db_untouched`, `test_v1_database_migrates_in_place` | OK |
| 11 | Studio flow: register, sign in, save/reload, collection with value + error cases run on real LAMBDA3, unsaved edits kept across an auth failure | `test_studio_flow_end_to_end`, `test_authenticated_collection_run_against_lambda3`, `test_failed_save_after_logout_leaves_server_copy`, `test_reauth_form_is_inline`, `test_studio_pages_and_static_adapters_exist` | OK |
| — | API contract matches implementation | `test_every_flask_route_is_documented_and_vice_versa`, `test_auth_responses_validate_against_openapi`, `test_library_responses_validate_against_openapi` | OK |

## What the representative tests demonstrate

**`test_studio_flow_end_to_end` (item 11).** Starts the studio and LAMBDA3 on
real ports and runs `tests/studio_flow.mjs` under Node. That script imports the
same `auth.js` and `storage.js` the browser loads; it supplies only
`location.origin` and a cookie-jar `fetch` that sends `Origin` the way a
browser does. Observed:

- register and sign in as `alice`; the response body never contains the session cookie value;
- after a simulated page reload (fresh JS state, same cookie), a save succeeds with revision 1;
- a four-case collection run on real LAMBDA3 gives `fact-5` → `value:120`, `if then` → `error:syntax`, `1 + true` → `error:type`, and a deliberately wrong `2 + 2` expecting `5` fails with `got "4" expected "5"` (3 passed, 1 failed, as intended); an unreachable RPC port reports `transport:` failures;
- `mallory` gets `404 record_not_found` for alice's program and an empty list;
- a second device changes alice's password, so alice's next save gets `401 authentication_required`; a re-sign-in with the old password fails; re-sign-in with the new one succeeds through the same adapter; the **unsaved draft** is then saved unchanged (revision 2);
- a save with the old ETag gets `409 revision_conflict`; after sign-out, `me` is `401` and the cookie is gone;
- the post-sign-in redirect accepts `/studio` and `/studio?x=1`, and maps `//evil.example`, `https://evil.example/`, `/\evil.example`, and empty to `/studio`.

**`test_killed_process_keeps_committed_and_drops_uncommitted` (item 10).** A
child Python process opens the real database, writes inside `BEGIN IMMEDIATE`,
and calls `os._exit(9)`, first without committing and then right after
`COMMIT`. On reopen, the uncommitted row is absent, the committed row is
present, and `PRAGMA integrity_check` is `ok`. This is process termination, not
a simulated rollback.

**`test_backup_has_no_session_material_and_restore_revokes` (item 10).** A backup
taken while a user is signed in has zero rows in `sessions`, `csrf_contexts`,
`auth_attempts`, and `list_snapshots`, and the raw cookie value does not appear
anywhere in the file bytes. After restore, the old cookie gets `401`, the user
can sign in again, and the saved program is present.

**`test_token_from_another_session_is_rejected` (item 5).** Two sessions of the
same account swap CSRF tokens, and both mutations get `403`. A third account
using the first account's token also gets `403`.

**`test_forwarded_headers_ignored_unless_trusted` (item 9).** Four failed sign-ins
from one client, each with a different forged `X-Forwarded-For` and
`CF-Connecting-IP`, give `401, 401, 401, 429`: the forged headers do not create
new client keys. With `trust_proxy_headers=True` (the Cloudflare deployment),
the same requests are keyed by `CF-Connecting-IP`.

**`test_full_auth_flow_logs_no_secrets` (item 4).** Runs a real HTTP server with
root logging at `DEBUG`. It goes through register, failed login, login, create,
password change, and logout, then asserts the captured log contains none of:
both passwords, every CSRF token, every session cookie value, or the stored
Argon2 verifier (whole and hash part).

**`test_cross_account_isolation_and_cursors` (item 7).** A second account gets
`404` on all nine read/update/delete routes for another account's program,
collection, and case, sees an empty list, and gets `400` when replaying the
first account's pagination cursor.

## Test-only helpers

`tests/support.py` builds an isolated app on a temporary SQLite file and lets a
test lower session lifetimes or throttle thresholds (for example a 1-second
idle timeout). `ApiClient` wraps the Flask test client with `Origin` and
`X-CSRF-Token` headers. `test_oversized_login_password_skips_argon2` wraps
`verify_password` with a spy (`mock.patch(..., wraps=...)`) only to count calls;
the real function still runs. None of these helpers are used by `serve.py`.

## Other checks run

| Check | Command | Observed |
| --- | --- | --- |
| Assign07 own suite | `python -m unittest discover -s tests` in `assigns/07/MySolution` | 67 tests OK (55 s) |
| Provided Assign07 suite | `python -m unittest discover -s TEST` in `assigns/07` against LAMBDA3 on :8000 | 15 tests OK |
| Argon2id benchmark | `tools/bench_argon2.py` | 19 MiB/t=2/p=1: 28.8 ms hash, 28.4 ms verify (median of 15) |
| Backup CLI | `backup`, `verify`, `verify` on a junk file, `restore`, `integrity` on a temp data dir | Backup validated; junk file rejected with exit 1; restore kept a `pre-restore-*.db` copy; `integrity` printed `ok` |
| LAMBDA3 trace | `tools/lambda3_trace.py` (default program, `"1 + true"`, `"if then"`) | `42 : sint`; `TypeCheckError: +: expected bool, got sint` (-32011); `LambdaSyntaxError line 1 col 4` (-32010) |

## Manual studio check (before recording)

1. Start `serve.py` and `serve_lambda.py`; open `http://127.0.0.1:8001/register`.
2. Register, sign in, save a program, reload the page, edit and save again.
3. Create a collection with a value case and a syntax-error case, then **Run collection**.
4. Edit the program without saving, sign out in a second tab, and press
   **Save program** in the first tab. The inline sign-in form appears with
   the draft still in place. Sign in there, then save again.

## Bonus: public HTTPS deployment checks

Launcher: `tools/public_deploy.py`. Checker: `tools/public_checks.py
--restart-studio`, which talks to the public `https://…trycloudflare.com`
origin. Its requests leave the host and come back through Cloudflare's edge,
like any outside client's.

_Results for the current deployment are recorded below after each launch
(URL from `deploy/public_url.txt`). No credentials are recorded._

| Check | Result |
| --- | --- |
| Pages `/`, `/signin`, `/register`, `/studio` over HTTPS | pending relaunch |
| Unauthenticated `GET /api/v1/programs` → 401 | pending relaunch |
| Registration and sign-in | pending relaunch |
| `Secure` + `__Host-` session cookie | pending relaunch |
| Authenticated program create | pending relaunch |
| Page reload gets a session-bound CSRF token; save succeeds | pending relaunch |
| Invalid CSRF token → 403; foreign `Origin` → 403 | pending relaunch |
| Real LAMBDA3 over public `/rpc`: value `42`, `-32010`, `-32011` | pending relaunch |
| HSTS header | pending relaunch |
| Cross-account get → 404 | pending relaunch |
| Saved program remains after the studio process is restarted behind the tunnel | pending relaunch |
| Different device on a different network (phone on cellular): register, sign in, save, reload | pending (manual) |

An earlier deployment, before the session-bound CSRF change, passed the pages,
401, registration/sign-in, cookie, create, invalid-CSRF, cross-account, and
restart checks on December 7, 2026. All rows are re-run on the current code.
