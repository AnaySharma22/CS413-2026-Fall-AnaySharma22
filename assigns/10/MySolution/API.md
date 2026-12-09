# LAMBDA-studio API (Assign10)

Version **1.0**. Extends the Assign09 library API with application-managed
password accounts, HttpOnly cookie sessions, CSRF protection, per-account
ownership, and durable SQLite storage. The machine-readable contract is
`schema/openapi.yaml` (OpenAPI 3.1); `tests/test_contract.py` checks that every
Flask route is documented there (and vice versa) and that real responses
validate against it.

Base URL (local): `http://127.0.0.1:8001/api/v1`. All paths below are relative
to it unless they start with `/rpc` or a page path.

Every example in this file was captured from the running application; IDs and
tokens are shortened with `…`, and passwords are shown only as `<password>`.

## 1. Transport, cookies, and CSRF

| Rule | Value |
| --- | --- |
| Origin | Studio pages and API share one origin (`STUDIO_APP_ORIGIN`, default `http://127.0.0.1:8001`). No CORS is configured on this API. |
| Bodies | JSON; requests need `Content-Type: application/json` (`415` otherwise); 1 MiB maximum (`413`) |
| Session cookie | `studio_session` on loopback HTTP; `__Host-studio_session` when `STUDIO_SECURE_COOKIES=1` |
| Cookie attributes | `HttpOnly; Path=/; SameSite=Lax`, plus `Secure` when `STUDIO_SECURE_COOKIES=1`; never a `Domain` attribute; `Max-Age` = 12-hour absolute lifetime |
| Session value | 256-bit random opaque token (`secrets.token_urlsafe(32)`). The server stores only `SHA-256(token)`. JavaScript never reads it. |
| CSRF header | `X-CSRF-Token: <token>` — the exact string from a `csrf_token` JSON field |
| Where the browser gets the token | `GET /auth/csrf` (page load), or the `csrf_token` field of the login and password-change responses. `static/auth.js` keeps it in a JavaScript variable only (never cookies, `localStorage`, or URLs). |
| Origin check | Every unsafe method and `GET /auth/csrf` require `Origin` to be an allowed origin (exact match). A missing `Origin` is accepted only when `Sec-Fetch-Site` is absent, `same-origin`, or `same-site` and the `Host` is the app's own host; the CSRF token is still required. |
| Response headers | `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy: same-origin`, `Cache-Control: no-store` on `/api/`; `Strict-Transport-Security` when secure cookies are on |

### CSRF contexts

A CSRF token is a synchronizer token. The server stores only its SHA-256 hash in
`csrf_contexts`, with a 2-hour lifetime. Each context is one of:

| Kind | Issued by | Accepted by |
| --- | --- | --- |
| Anonymous | `GET /auth/csrf` without a valid session cookie | `POST /auth/register`, `POST /auth/login` only |
| Session-bound | `GET /auth/csrf` with a valid session cookie; the login and password-change responses | Logout, password change, every library mutation — **only together with the exact session cookie it was issued for**. Register/login also accept it from that same session. |

Consequences, each covered by a test in `tests/test_hardening.py`:

- An anonymous token cannot authorize a library mutation (`403`).
- A token issued to one session is rejected with another session's cookie, even for the same account (`403`).
- Sign-in rotates the session, so tokens from the previous context stop working. Password change revokes every session and CSRF context for the account, then issues a fresh pair. Logout deletes the session's contexts.

## 2. Sessions

| Property | Value |
| --- | --- |
| Idle timeout | 30 minutes since last activity (each authenticated request extends it) |
| Absolute lifetime | 12 hours since sign-in |
| Storage | SQLite `sessions`: token hash, account ID, created, last activity, idle and absolute expiry, revoked flag |
| Restart | Sessions are durable: a service restart does **not** sign anyone out until expiry or revocation |
| Backup / restore | Backups contain no session rows, so a restore signs every user out (see §8) |
| Sign-in | Creates a new session; any session cookie the browser already sent is revoked (fixation defense) |
| Password change | Revokes every session of the account and sets a new cookie for the caller |
| Logout | Marks the session revoked and clears the cookie (`Max-Age=0`) |

A cookie alone never makes a session valid: every protected request looks up
the hash and checks revocation and both expiries. Missing, malformed, unknown,
expired, and revoked sessions all return the same `401 authentication_required`.
The API never redirects to an HTML page.

## 3. Public and authenticated routes

| Method and route | Access | Protections |
| --- | --- | --- |
| `GET /health` | Public | None; no mutation |
| `GET /client-config` | Public | Returns only non-secret hints (LAMBDA3 URL, cookie mode, app origin) |
| `GET /auth/csrf` | Public bootstrap | Origin check |
| `POST /auth/register` | Pre-auth | Origin + CSRF (anonymous or own-session token) + throttle |
| `POST /auth/login` | Pre-auth | Origin + CSRF (anonymous or own-session token) + throttle |
| `POST /auth/logout` | Session | Origin + session-bound CSRF |
| `GET /auth/me` | Session | Returns public account ID and username only |
| `PUT /auth/password` | Session | Origin + session-bound CSRF + throttle |
| All `/programs…` and `/collections…` routes, including nested cases | Session | Safe `GET`s need only the session; every `POST`/`PUT`/`DELETE` needs Origin + session-bound CSRF |
| Pages `/`, `/signin`, `/register`, `/studio`, `/static/…` | Public | Static files only |
| `POST /rpc` (separate Assign07 service) | Public, separate service | No access to accounts or library data (§9) |

State-changing operations never use `GET`.

## 4. Accounts and passwords

| Rule | Value |
| --- | --- |
| Username | Trimmed; 3–32 ASCII letters, digits, `_`, `-`; first character a letter or digit; unique case-insensitively (stored normalized and as displayed) |
| Account ID | Random opaque hex string, immutable; the only owner key. The username is never used for ownership. |
| Password length | 15–256 Unicode code points, counted after NFC normalization; no truncation |
| Composition | No composition rules; spaces, punctuation, and any Unicode accepted; paste and password managers work (`autocomplete` attributes set) |
| Blocklist | Common and context-specific passwords (`studio_db/config.py` `PASSWORD_BLOCKLIST`), compared case-insensitively → `400` with an actionable message |
| Hash | Argon2id via `argon2-cffi`: 19 MiB memory, time cost 2, parallelism 1, 16-byte salt, 32-byte hash. Parameters are encoded in each verifier, and `check_needs_rehash` upgrades verifiers after a successful login. |
| Measured cost | ~29 ms per hash or verify on the development machine (`tools/bench_argon2.py`, median of 15) |
| Verification | `PasswordHasher.verify`; any malformed or unsupported verifier fails closed with the generic `401` |
| Oversized sign-in input | A non-string or >256-code-point password is rejected before any hashing, with the same generic `401` |

### Throttling

Failures are counted in SQLite `auth_attempts` under two keys at once: an
account key (`user:<name>` for login, `register:<name>`, `pwchange:<account id>`)
and a client key (`ip:<address>`). After 5 failures within 15 minutes, a key is
locked for 1 s, then 2, 4, 8, 16, and at most 30 s for each further failure in
the window. A locked key gets `429 rate_limited` with `retry_after` (seconds) and a
`Retry-After` header. Locks always expire, so an attacker cannot keep a victim
locked out for more than 30 s at a time. A successful sign-in clears both keys.
Rejected registrations (policy failures) also count toward the client key.

The client key is the TCP peer address. `CF-Connecting-IP` / `X-Forwarded-For`
are used only when `STUDIO_TRUST_PROXY=1`, which is set only behind a proxy
that overwrites those headers (for example PythonAnywhere).

## 5. Ownership, capacity, and cursors

- Every library query filters on `owner_id = <account id from the session>`.
  Request bodies, query strings, and URLs never carry an owner ID; extra fields
  are rejected as `400`.
- Another account's program, collection, or case returns the same `404
  record_not_found` as a nonexistent ID. Lists never include it.
- Name uniqueness, revisions, and capacity are per account: 1,000 programs,
  1,000 collections, 100 cases per collection (`409 capacity_limit`). Two
  users may both own a program named `fact`.
- **Cursors:** the first page of a list that does not fit stores a snapshot
  row in `list_snapshots` (owner ID, kind, full JSON copy of the list). The
  opaque `next_cursor` encodes the owner ID, kind, snapshot ID, and offset.
  Later pages are read only from that snapshot, and only when both the
  cursor's owner and the snapshot row's owner match the session account.
  Another account replaying the cursor gets `400 invalid_request`.
- **Cursor lifetime:** snapshots persist across restarts, up to 200 per account;
  the oldest is pruned first. Snapshots are not included in backups. An
  unknown, pruned, malformed, or other-account cursor is `400 invalid_request`
  (`cursor is unknown or expired` / `cursor is invalid`).

## 6. Library contract (retained from Assign09)

### Limits

| Limit | Value | Error |
| --- | --- | --- |
| Request body | 1 MiB | `413` |
| `source` | 1 to 65,536 UTF-8 bytes | `400` |
| `name` (after trimming) | 1 to 128 characters | `400` |
| `description` | 0 to 1,024 characters | `400` |
| `limit` query | 1 to 100, default 50 | `400` |
| Cases per collection | 100 | `409 capacity_limit` |
| Programs / collections per account | 1,000 each | `409 capacity_limit` |
| Live list snapshots per account | 200, oldest pruned | `400` for the pruned cursor |

### Records

Timestamps are UTC ISO 8601 with milliseconds and `Z`. IDs are opaque and
generated by the service.

| Record | Fields |
| --- | --- |
| Program | `id`, `name`, `source`, `description`, `created_at`, `updated_at`, `revision` |
| Collection | `id`, `name`, `description`, `created_at`, `updated_at`, `revision`, `cases` (ordered array) |
| Case (embedded) | `id`, `name`, `source` (snapshot, independent of any program), `expected`, `description` |
| Expected | exactly one of `{"kind":"value","value":"<string>"}`, `{"kind":"error","category":"syntax"}`, `{"kind":"error","category":"type"}` |

`value` is the formatted value from LAMBDA3 `lambda.interpret`; `syntax` and
`type` correspond to JSON-RPC errors `-32010` and `-32011`. The database stores
these as data and never runs them.

| Request body | Required | Optional |
| --- | --- | --- |
| Program create/update | `name`, `source` | `description` |
| Collection create/update | `name` | `description` |
| Case create/update | `name`, `source`, `expected` | `description` |

Server-managed fields (`id`, timestamps, `revision`, `cases`, any owner field)
and unknown members are rejected with `400`. `PUT` replaces every client field.

### Routes

| Method and route | Request | Success |
| --- | --- | --- |
| `POST /programs` | program body | `201 {"program": Program}` + `ETag` |
| `GET /programs?limit=&cursor=` | query | `200 {"items": [Program], "next_cursor": string \| null}` |
| `GET /programs/{id}` | — | `200 {"program": Program}` + `ETag` |
| `PUT /programs/{id}` | program body + `If-Match` | `200 {"program": Program}` + `ETag` |
| `DELETE /programs/{id}` | `If-Match` | `204` |
| `POST /collections` | collection body | `201 {"collection": Collection}` + `ETag` |
| `GET /collections?limit=&cursor=` | query | `200 {"items": [Collection], "next_cursor": string \| null}` |
| `GET /collections/{id}` | — | `200 {"collection": Collection}` + `ETag` |
| `PUT /collections/{id}` | collection body + `If-Match` | `200`, cases unchanged |
| `DELETE /collections/{id}` | `If-Match` | `204`, its cases removed in the same transaction |
| `POST /collections/{id}/cases` | case body + collection `If-Match` | `201 {"collection": Collection}` + `ETag` |
| `PUT /collections/{id}/cases/{case_id}` | case body + collection `If-Match` | `200 {"collection": Collection}` + `ETag` |
| `DELETE /collections/{id}/cases/{case_id}` | collection `If-Match` | `200 {"collection": Collection}` + `ETag` |

### Revisions and conditional writes

New records start at revision `1`. `ETag` is the quoted decimal revision
(`"3"`). Updates require `If-Match`: a missing header is `428`, malformed is
`400`, stale is `409 revision_conflict` with `current_revision`, and the record
is unchanged. Case mutations take the parent collection's `If-Match` and bump the
collection's revision. Check order: authentication (`401`) → Origin/CSRF
(`403`) → record exists for this account (`404`) → `If-Match` present (`428`) →
body valid (`415`/`400`) → inside one transaction: revision, capacity,
uniqueness, then the write.

### Pagination snapshots

Lists are in creation order. A first page that holds everything returns
`next_cursor: null` and stores nothing. Otherwise later pages come from the
stored snapshot, so records added, edited, or deleted after the first page do
not change later pages (§5 for owner binding and lifetime).

## 7. Status codes and errors

Every API error uses one envelope:

```json
{"error": {"code": "authentication_required", "message": "Sign in to continue."}}
```

| Status | `code` | When |
| --- | --- | --- |
| 400 | `invalid_request` | Invalid JSON, fields, query, `If-Match` format, password/username policy, bad cursor |
| 401 | `authentication_required` | Missing, malformed, unknown, expired, or revoked session |
| 401 | `authentication_failed` | Wrong credentials (same message for unknown user and wrong password) |
| 403 | `csrf_failed` | Missing/invalid/mismatched CSRF token or disallowed Origin, with a valid or absent session |
| 404 | `record_not_found` | Missing record, another account's record, or unknown route |
| 405 | `invalid_request` | Known path, unsupported method (`Allow` header set) |
| 409 | `duplicate_name` / `revision_conflict` / `capacity_limit` | Uniqueness, stale `If-Match` (with `current_revision`), limits |
| 413 | `invalid_request` | Body over 1 MiB |
| 415 | `invalid_request` | Body not `application/json` |
| 428 | `invalid_request` | `If-Match` required |
| 429 | `rate_limited` | Throttled auth attempt (`retry_after` seconds + `Retry-After`) |
| 500 | `internal_error` | Unexpected failure; message is always `internal server error` |

Messages never include stack traces, database paths, SQL, hash parameters, or
session records. Storage errors roll the transaction back and return `500`;
they are never reported as a successful mutation.

## 8. Durability, backup, and retention

- SQLite in WAL mode with `synchronous=FULL`; `foreign_keys=ON` on every
  connection; one connection used under a process lock.
- Each mutation is one `BEGIN IMMEDIATE … COMMIT` transaction. The HTTP
  response is sent only after `COMMIT` returns, so a `2xx` means committed.
  A crash before commit leaves the prior state; WAL recovery on the next open
  discards the incomplete transaction.
- Schema: `meta.schema_version` (currently 2). `Database.migrate()` runs on every
  open: it creates missing tables and applies versioned upgrades in one
  transaction (v1→v2 added `csrf_contexts.session_hash`).
- `tools/backup.py backup` uses SQLite's online backup API into
  `data/backups/studio-<UTC timestamp>.db` while the service runs, then strips
  `sessions`, `csrf_contexts`, `auth_attempts`, and `list_snapshots`, runs
  `VACUUM`, and validates the copy. Backups keep accounts (including password
  verifiers), programs, collections, and cases, so access must be restricted.
- `tools/backup.py restore <file>` (service stopped) validates the backup
  (`integrity_check`, required tables, schema version, `foreign_key_check`),
  saves the current database as `pre-restore-<timestamp>.db`, stages and
  re-validates a scrubbed copy, removes stale `-wal`/`-shm` files, and swaps the
  file in with an atomic rename. Every user is signed out.
- Account deletion is not implemented. Data is retained until an operator
  deletes or restores the database file. Backups are retained until deleted.

## 9. Separate LAMBDA3 JSON-RPC service

`POST /rpc` is the Assign07 service (`serve_lambda.py`, default
`http://127.0.0.1:8000/rpc`). It parses, type-checks, interprets, and compiles
LAMBDA source in a separate worker process. It has no database connection and
no access to accounts, sessions, or library data. Its methods, schemas, limits,
and examples are specified in
[`assigns/07/MySolution/RPC.md`](../../07/MySolution/RPC.md). In summary:

| Limit | Value |
| --- | --- |
| `source` | 65,536 UTF-8 bytes (`-32602` before any LAMBDA3 call) |
| Time per call | 5 s (`-32012`); the worker process is killed at the deadline |
| Result size | 1,000,000 characters (`-32014`) |
| Errors | `-32010` syntax, `-32011` type, `-32013` runtime/recursion depth |

`serve_lambda.py` adds CORS for the configured studio origins only (no
wildcard, no credentials). In the public deployment the studio instead proxies
`POST /rpc` on its own origin (`STUDIO_LAMBDA_UPSTREAM`), and LAMBDA3 stays on
loopback. `GET /client-config` tells the studio which URL to use.

## 10. Examples

### CSRF bootstrap (anonymous)

```http
GET /api/v1/auth/csrf
Origin: http://127.0.0.1:8001

HTTP/1.1 200 OK
{"csrf_token": "kgRKiAPo…", "bound_to_session": false}
```

### Registration (generic acknowledgement)

```http
POST /api/v1/auth/register
Origin: http://127.0.0.1:8001
X-CSRF-Token: kgRKiAPo…
Content-Type: application/json

{"username": "alice", "password": "<password>"}

HTTP/1.1 200 OK
{"status": "ok", "message": "If the username is available, the account was created."}
```

Registering `alice` again returns the identical body, so the response does not
reveal whether a name is taken. Policy failures are explicit:

```http
HTTP/1.1 400 Bad Request
{"error": {"code": "invalid_request", "message": "password must be at least 15 characters"}}

HTTP/1.1 400 Bad Request
{"error": {"code": "invalid_request", "message": "password is too common or context-specific; choose a longer unique phrase"}}
```

### Sign-in

```http
POST /api/v1/auth/login
Origin: http://127.0.0.1:8001
X-CSRF-Token: kgRKiAPo…
Content-Type: application/json

{"username": "alice", "password": "<password>"}

HTTP/1.1 200 OK
Set-Cookie: studio_session=Yd2v…; Expires=…; Max-Age=43200; HttpOnly; Path=/; SameSite=Lax
{"user": {"id": "1772f221…", "username": "alice"}, "csrf_token": "j3LtEFrB…"}
```

A wrong password and an unknown username give the same response:

```http
HTTP/1.1 401 Unauthorized
{"error": {"code": "authentication_failed", "message": "Invalid username or password."}}
```

Throttled:

```http
HTTP/1.1 429 Too Many Requests
Retry-After: 1
{"error": {"code": "rate_limited", "message": "Too many attempts. Try again later.", "retry_after": 1}}
```

### Page reload while signed in (session-bound token)

```http
GET /api/v1/auth/csrf
Cookie: studio_session=Yd2v…
Origin: http://127.0.0.1:8001

HTTP/1.1 200 OK
{"csrf_token": "LXPPV5e1…", "bound_to_session": true}
```

### Current user

```http
GET /api/v1/auth/me
Cookie: studio_session=Yd2v…

HTTP/1.1 200 OK
{"user": {"id": "1772f221…", "username": "alice"}}
```

### Authenticated create (session cookie + CSRF header)

```http
POST /api/v1/programs
Cookie: studio_session=Yd2v…
Origin: http://127.0.0.1:8001
X-CSRF-Token: j3LtEFrB…
Content-Type: application/json

{"name": "double", "source": "let double = lam (x: sint) => x * 2 in double(21) end"}

HTTP/1.1 201 Created
ETag: "1"
{"program": {"id": "99110b19…", "name": "double", "source": "let double = lam (x: sint) => x * 2 in double(21) end",
 "description": "", "created_at": "2026-12-08T01:07:05.044Z", "updated_at": "2026-12-08T01:07:05.044Z", "revision": 1}}
```

### Update, then a stale revision conflict

```http
PUT /api/v1/programs/99110b19…
If-Match: "1"
… {"name": "double", "source": "1"}

HTTP/1.1 200 OK
ETag: "2"
{"program": {…, "source": "1", "revision": 2}}
```

A second client still holding `"1"`:

```http
PUT /api/v1/programs/99110b19…
If-Match: "1"
… {"name": "double", "source": "2"}

HTTP/1.1 409 Conflict
{"error": {"code": "revision_conflict", "message": "If-Match does not match the current revision", "current_revision": 2}}
```

### Missing or expired session

```http
GET /api/v1/programs
(no cookie, or an expired / revoked / forged one)

HTTP/1.1 401 Unauthorized
{"error": {"code": "authentication_required", "message": "Sign in to continue."}}
```

### Failed CSRF check and disallowed Origin

```http
POST /api/v1/programs
Cookie: studio_session=Yd2v…
Origin: http://127.0.0.1:8001
X-CSRF-Token: forged

HTTP/1.1 403 Forbidden
{"error": {"code": "csrf_failed", "message": "CSRF validation failed."}}
```

```http
POST /api/v1/programs
Cookie: studio_session=Yd2v…
Origin: https://evil.example
X-CSRF-Token: j3LtEFrB…

HTTP/1.1 403 Forbidden
{"error": {"code": "csrf_failed", "message": "Origin not allowed."}}
```

### Cross-account lookup

`bob` signs in and asks for alice's program:

```http
GET /api/v1/programs/99110b19…
Cookie: studio_session=<bob's session>

HTTP/1.1 404 Not Found
{"error": {"code": "record_not_found", "message": "program not found"}}

GET /api/v1/programs
HTTP/1.1 200 OK
{"items": [], "next_cursor": null}
```

### Password change and sign-out

```http
PUT /api/v1/auth/password
Cookie: studio_session=Yd2v…
Origin: http://127.0.0.1:8001
X-CSRF-Token: j3LtEFrB…
Content-Type: application/json

{"current_password": "<password>", "new_password": "<new password>"}

HTTP/1.1 200 OK
Set-Cookie: studio_session=<new token>; …; HttpOnly; Path=/; SameSite=Lax
{"status": "ok", "csrf_token": "<new token>"}
```

```http
POST /api/v1/auth/logout
Cookie: studio_session=<current>
Origin: http://127.0.0.1:8001
X-CSRF-Token: <current csrf>

HTTP/1.1 200 OK
Set-Cookie: studio_session=; Expires=Thu, 01 Jan 1970 00:00:00 GMT; Max-Age=0; HttpOnly; Path=/; SameSite=Lax
{"status": "ok"}
```

### Client configuration

```http
GET /api/v1/client-config

HTTP/1.1 200 OK
{"app_origin": "http://127.0.0.1:8001", "lambda_rpc_url": "http://127.0.0.1:8000/rpc", "secure_cookies": false}
```

## 11. Out of scope

Email verification, password reset, account recovery, MFA, social login, and
account deletion are not implemented. This local account system does not
prove anyone's identity and offers no production-grade recovery.
