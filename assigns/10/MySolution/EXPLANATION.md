# Project explanation — Assign10

This report supports the final-project walkthrough. Every behavior claimed here
is backed by a test (`TESTING.md`), a captured request/response (`API.md`), or
the output of a tool in `tools/`. Numbers are from runs on December 7, 2026.

## 1. Architecture and design

```text
Browser (one origin)                          Assign07 LAMBDA3 (:8000)
  register.html / signin.html  forms            serve_lambda.py (CORS for studio origins)
  studio.html + app.js         UI only            lambda_rpc/jsonrpc.py   envelope
    auth.js     auth adapter (CSRF in memory)     lambda_rpc/service.py   param checks
    storage.js  storage adapter (REST, If-Match)  lambda_rpc/worker.py    killable process
        |  cookie sent by the browser                   -> lambda3.py (provided, unchanged)
        v                                                 ^
Flask  studio_db/app.py (:8001)                           | JSON-RPC from storage.js
  routes, JSON errors, security headers                   | (or same-origin /rpc proxy
  auth layer  studio_db/auth/                             |  in the public deployment)
    passwords.py  NFC, policy, Argon2id verifier
    sessions.py   opaque token -> SHA-256 lookup, expiry, revocation
    csrf.py       session-bound synchronizer tokens
    rate_limit.py account key + client key, bounded delays
    accounts.py   register / login / change password
  library layer   service.py  Assign09 validation; owner = session account
  storage adapter store.py    parameterized SQL, revisions, snapshots, capacity
        v
SQLite data/studio.db  (WAL, synchronous=FULL, foreign_keys=ON)
```

**Responsibilities and boundaries.**

- The browser never creates or sees an owner ID or session secret. `app.js`
  holds UI state only, and every request goes through `auth.js` or
  `storage.js`.
- The auth layer owns credentials, sessions, and CSRF. Routes call it but never
  look at verifiers or token hashes themselves.
- Library code receives one value from auth, the verified `account_id`, and
  `store.py` puts it in every `WHERE owner_id = ?`.
- The library never runs LAMBDA, and LAMBDA3 never touches the database. The
  only bridge between them is the studio page, which reads saved cases and
  sends their source to `/rpc`.

**Trace: "Save program".** `app.js` calls `storage.updateProgram(id, form, etag)`.
The request is `PUT /api/v1/programs/<id>` with the session cookie, which the
browser attaches automatically, plus `If-Match`, `X-CSRF-Token`, and `Origin`.
On the server, `_require_session()` hashes the cookie and looks up `sessions`.
It checks revoked, idle, and absolute expiry, then slides the idle expiry.
`_require_mutation(session)` checks `Origin` against the exact allowed origins,
then checks that the CSRF row's `session_hash` equals this session's hash.
`DatabaseService.update_program(account_id, …)` validates the body, and
`SqliteStore` runs one `BEGIN IMMEDIATE` transaction: it finds the row with
`id = ? AND owner_id = ?` (else 404), compares the revision (else 409), checks
uniqueness, then runs `UPDATE … revision = revision + 1` and `COMMIT`. Only then
does Flask send `200` with `ETag: "2"`.

**Trace: "Run collection".** `runCollection()` deep-copies the collection's
cases (`structuredClone`) before the first call. For each copy, it posts
`lambda.interpret` (value cases) or `lambda.typecheck` (error cases) to the RPC
URL from `/api/v1/client-config`. It compares the result to `expected` and
reports the outcome with the case ID and the captured source. Editing a case
during a run cannot change what is reported.

**Design choices and tradeoffs.**

| Choice | Why | Cost |
| --- | --- | --- |
| SQLite, one file, one process | Transactional, durable, no server to run, backup API built in | One writer at a time; no horizontal scaling |
| One shared connection under an `RLock` | Simple and correct: no cross-connection races | Requests serialize at the store |
| Durable sessions (hash in SQLite) | A restart does not sign everyone out | Must scrub sessions from backups (done) |
| Argon2id 19 MiB / t=2 / p=1 | The brief's minimum; measured 28.8 ms hash / 28.4 ms verify, so sign-in stays fast and a test suite of ~100 hashes stays quick | Weaker than 64 MiB/t=3 (153 ms measured); parameters live in each verifier, so raising them later upgrades hashes on login |
| Throttling: 5 failures / 15 min, 1 s doubling to 30 s | Slows online guessing; a lock always expires, so a victim is never locked out for long | Users sharing a NAT share a client key |
| Same origin for studio and API | Cookies need no CORS or credentials mode, and the Origin check is exact | LAMBDA3 is on another port locally (CORS allowlist); public deploy embeds `/rpc` |
| Local single-process default; PythonAnywhere for the public HTTPS bonus | Matches the brief locally; stable HTTPS URL without keeping a laptop up | Free host: CPU-second quotas and idle reloads |

## 2. Authentication, sessions, and authorization

**Registration** (`POST /auth/register`). The username is trimmed, validated
(3–32 ASCII `[A-Za-z0-9_-]`, letter or digit first), and casefolded for a
unique `username_normalized`; the display form is kept. The password is NFC
normalized and checked for 15–256 code points and against the blocklist, then
hashed with Argon2id. A new account gets a random immutable ID. A duplicate
username returns **the same `200` body** as a new one ("If the username is
available, the account was created."), so the response cannot be used to probe
which names exist. The password is hashed before the lookup in both cases, so
the timing matches too. Policy failures return a specific `400` message, because
those reveal nothing about other users. Rejected attempts count toward
throttling under `register:<name>` and the client key.

**Sign-in** (`POST /auth/login`).

- Oversized or non-string passwords are rejected before any hashing
  (`test_oversized_login_password_skips_argon2`).
- An unknown username still runs one Argon2 verify against a fixed dummy
  verifier, so its timing and response match a wrong password: `401
  authentication_failed`, "Invalid username or password."
- Verification uses `PasswordHasher.verify`. A malformed verifier fails closed
  with the same 401.
- On success: `check_needs_rehash` upgrades old parameters, a new session is
  created, any session cookie the browser sent is revoked (fixation defense),
  and the response returns a session-bound CSRF token.

**Sign-out** marks the session revoked, deletes its CSRF contexts, and clears
the cookie with `Max-Age=0`. **Current user** (`GET /auth/me`) returns only
`{id, username}`. **Password change** verifies the current password (throttled
per account and client), then in **one transaction** stores the new verifier,
revokes every session of the account, deletes its CSRF contexts, and creates a
fresh session and token for the caller.

**Sessions.** `secrets.token_urlsafe(32)` gives 256 bits of randomness. Only
`SHA-256(token)` is stored, with account ID, creation, last activity, idle
expiry (30 min, sliding), absolute expiry (12 h), and a revoked flag. The
cookie is `HttpOnly; SameSite=Lax; Path=/`, has no `Domain`, and is `Secure`
with the `__Host-` name over HTTPS. A cookie alone is never trusted: an
expired or revoked row gives `401` even if the browser still sends it.
Sessions **survive a restart** (`test_sessions_survive_restart_until_expiry`).
Because restored backups contain no sessions, a restore signs everyone out.

**CSRF and Origin.** Every `POST`/`PUT`/`DELETE` needs an exact allowed
`Origin` and an `X-CSRF-Token`. Tokens are synchronizer tokens whose hashes are
stored in `csrf_contexts`, each either anonymous or bound to one session hash:

1. The sign-in page calls `GET /auth/csrf` without a session and gets an
   anonymous token, accepted only by register and login.
2. Login returns a token bound to the new session. When the studio page loads
   later, `GET /auth/csrf` sees the cookie and returns a token bound to that
   session (`bound_to_session: true`).
3. A token is accepted only with the session it was issued for. Swapping
   tokens between two sessions of the same user is rejected
   (`test_token_from_another_session_is_rejected`), and an anonymous token
   cannot authorize a library write.

`SameSite=Lax` stops cross-site cookie sending on most `POST`s, but it is only
defense in depth.

**Sensitive values** never logged, returned, or stored in the browser:
passwords, verifiers, session tokens (raw or hashed), and CSRF tokens. The CSRF
token lives in a JS variable only. `test_full_auth_flow_logs_no_secrets` checks
real server logs for all of them.

**Ownership.** `owner()` returns `_require_session().account_id`. Request
bodies with an owner field are rejected as unknown members. In `store.py`,
every read and write filters on `owner_id`. Uniqueness is
`UNIQUE(owner_id, name)`, capacity counts the caller's rows only, and revisions
are per record. Cursors embed the owner ID, and the snapshot row is also looked
up by `owner_id`.

**Another account's record** (`test_cross_account_isolation_and_cursors`): Bob
requesting Alice's program, collection, or case by its real ID gets **the same
`404 record_not_found`** as for a made-up ID, on all nine get/update/delete/case
routes. His list is empty, and replaying Alice's cursor is `400`. Without the
owner filter, Bob could read or overwrite Alice's data just by learning an ID.

## 3. REST API and durable storage

**Routes and formats.** The Assign09 library routes are unchanged apart from
requiring authentication: programs, collections, and nested cases. Bodies are
JSON objects with no unknown members. Errors use one envelope `{"error":
{"code", "message", …}}` with `401` (session), `403` (CSRF/Origin), `404`
(missing or not yours), `409` (duplicate/stale/capacity), `428` (no
`If-Match`), and `429` (throttled). `tests/test_contract.py` validates real
responses against `schema/openapi.yaml` and checks that the documented routes
equal the implemented routes.

**ETags and revisions.** `ETag: "<revision>"`; updates need `If-Match`. A stale
value returns `409 revision_conflict` with `current_revision`, and the studio
keeps the user's edits and offers "Reload server copy". Case mutations bump the
parent collection's revision.

**Pagination snapshots and cursor lifetime.** A first page that does not fit
stores a JSON snapshot in `list_snapshots(owner_id, kind, payload)`. Later pages
read only the snapshot, so concurrent edits do not shift pages. Snapshots persist
across restarts and are capped at 200 per account (oldest pruned). They are not
in backups. Replay by another account, or of a pruned or forged cursor, is `400`.

**Schema.**

| Table | Holds |
| --- | --- |
| `accounts` | `id` (random, immutable owner key), `username_normalized` UNIQUE, `username_display`, `password_verifier` (`$argon2id$v=19$m=19456,t=2,p=1$salt$hash`), timestamps |
| `sessions` | `token_hash` PK, `account_id` FK, `created_at`, `last_activity`, `idle_expires_at`, `absolute_expires_at`, `revoked` |
| `csrf_contexts` | `token_hash` PK, `account_id` (NULL = anonymous), `session_hash`, `created_at`, `expires_at` |
| `auth_attempts` | throttle key, failure count, window start, `locked_until` |
| `programs`, `collections` | `owner_id` FK, `UNIQUE(owner_id, name)`, `revision`, timestamps |
| `cases` | `collection_id` FK (cascade), `owner_id`, `position` (UNIQUE per collection), `expected_json` |
| `list_snapshots` | per-owner pagination snapshots |
| `meta` | `schema_version` (2) |

**Transactions and durability.** Every mutation is a single `BEGIN IMMEDIATE …
COMMIT`, with all checks inside it, so a failed check or exception rolls back
completely. The HTTP response is built only after `COMMIT` returns. WAL with
`synchronous=FULL` means a committed transaction is on disk, and a transaction
interrupted mid-way is discarded on the next open. Evidence:
`test_killed_process_keeps_committed_and_drops_uncommitted` really kills a child
process with `os._exit(9)` inside a transaction and right after a commit. On
reopen, the uncommitted row is gone, the committed row is present, and
`integrity_check` is `ok`. Concurrent updates with the same `If-Match` produce
exactly one `200` and one `409` (`test_concurrent_updates_and_pagination_snapshot`).

**Migrations.** `Database.migrate()` runs on open. It creates missing tables,
then applies versioned steps in one transaction. For example, v1→v2 added
`csrf_contexts.session_hash` and dropped old unbound tokens
(`test_v1_database_migrates_in_place`). A database newer than the code is
refused.

**Backup, restore, recovery.**

- `tools/backup.py backup` uses SQLite's online backup API while the service
  runs. It writes to `data/backups/` (a separate file), deletes
  `sessions`/`csrf_contexts`/`auth_attempts`/`list_snapshots`, runs `VACUUM`
  so no deleted bytes remain, and validates the copy.
- `restore` (service stopped) validates the file (`integrity_check`, tables,
  schema version, `foreign_key_check`) and saves the current database as
  `pre-restore-*.db`. It then stages and re-validates a scrubbed copy, deletes
  stale `-wal`/`-shm` files so they cannot be replayed, and swaps the file in
  with an atomic rename.
- `test_backup_has_no_session_material_and_restore_revokes` shows the backup
  file has no session rows and does not contain the raw cookie bytes, and that
  the old cookie is `401` after restore while the data is intact. A junk file
  is rejected and the live database is untouched
  (`test_bad_backup_is_rejected_and_live_db_untouched`).
- Backups still hold password verifiers and must be access-restricted.

## 4. LAMBDA3 implementation walkthrough

LAMBDA3 is the provided `assigns/07/LAMBDA3/lambda3.py`, used unchanged. The
traces below are real output of `tools/lambda3_trace.py`. It calls the
module's own `_tokens`, `d0exp_parse`, `d0exp_typecheck`, `d0exp_evaluate`, and
`d0exp_compile`/`d0exp_compile_js`, and observes the type checker and evaluator
by wrapping `_TypeSolver.unify` and `d0exp_evaluate` from outside.

### 4.1 Scanning

`_tokens(source)` repeatedly matches one regular expression at the current
offset. The named groups are `space`, `comment` (`# …`), `int` (`[0-9]+`),
`name` (`[A-Za-z_][A-Za-z_0-9]*`), and `symbol` (`=>`, `->`, `<=`, `>=`, `==`,
`!=`, and single characters). Whitespace and comments are dropped. A name in the
keyword set (`lam`, `fix`, `if`, `let`, `in`, `end`, `true`, `list_cons`, …)
and every symbol become a token whose kind is the text itself. Each token
records its offset for error positions. Any other character raises
`LambdaSyntaxError` with line and column computed from the offset.

```text
source: let double = lam (x: sint) => x * 2 in double(21) end
tokens: let name:double = lam ( name:x : name:sint ) => name:x * int:2 in name:double ( int:21 ) end EOF
```

### 4.2 Parsing

`_Parser` is a recursive-descent parser with one token of lookahead (`take`,
`accept`). Precedence comes from the call chain `expression` (lam, fix, if,
let) → `comparison` (non-associative; chained comparisons are a syntax error) →
`additive` → `multiplicative` → `unary` (`-e` becomes `0 - e`) → `postfix`
(application `f(x)`, projection `.0`) → `atom` (ints, booleans, variables,
built-in operators, parenthesized and tuple expressions). The result is a tree
of `D0E…` dataclasses: `D0Eint`, `D0Ebtf`, `D0Evar`, `D0Eop2(name, l, r)`,
`D0Elam(x, body, ann)`, `D0Efix(f, x, body, ann, param_type)`, `D0Eapp`,
`D0Eif0`, and `D0Elets(declarations, body)`, among others.

```text
D0Elets
  D0Cval('double')
    D0Elam('x': sint)
      D0Eop2('*')
        D0Evar('x')
        D0Eint(2)
  in
    D0Eapp
      D0Evar('double')
      D0Eint(21)
```

A syntax error carries its position: `if then` → `LambdaSyntaxError line 1 col 4:
Expected an expression`.

### 4.3 Type checking

`d0exp_typecheck` is bidirectional checking with unification (`_TypeSolver`).

- Unknown types are metavariables `?tN`; `unify` binds them in a substitution,
  with an occurs check that rejects infinite types.
- Literals have fixed types. `+ - * /` unify both operands with `sint`, and
  comparisons return `bool`.
- `if` unifies the condition with `bool` and the two branches with each other.
- A lambda's parameter type comes from its annotation, from an expected
  function type, or a fresh `?t`.
- Application unifies the function's type with `argument → ?fresh`.
- `fix f(n: A): B` binds `f : A → B` inside its own body, so recursion
  type-checks.
- `let` declarations with `[T]` type parameters are generalized into schemes
  and instantiated freshly at each use (polymorphism).

Real unification sequence for the example:

```text
unify sint = sint            [*]        x : sint, 2 : sint
unify sint = sint            [*]
unify sint -> sint = sint -> ?t0   [function application]   double(21)
unify sint = sint            [function application]
unify sint = ?t0             [function application]
type: sint
```

A type error stops before evaluation: `1 + true` → `unify bool = sint [+]` →
`TypeCheckError: +: expected bool, got sint` (LAMBDA3's own wording). An unbound
variable is also a `TypeCheckError` ("unbound variable 'y'").

### 4.4 Evaluation

`d0exp_evaluate(expr, env)` is a **call-by-value** environment interpreter.
The environment is a linked list `ENVcns(name, value, rest)`, and lookup
(`d0env_search`) walks it from the innermost binding outward. Values are
`D0Vint`, `D0Vbtf`, tuples, lists, options, arrays, lazy values, and closures:
`D0Vlam(env, lam)` captures its defining environment, and `D0Vfix(env, fix)`
also binds itself when applied.

- `let` evaluates the bound expression before extending the environment.
- `if` evaluates only the chosen branch.
- Application (`_d0val_apply`) evaluates the function and the argument first,
  then evaluates the body in the closure's environment extended with the
  parameter. For `fix` it also extends with `f = <the closure itself>`, which
  makes recursion work.

Recursive trace for `fact(3)`, abridged from the tool's 32 lines (indent is
call depth, and each line is printed when that node finishes):

```text
D0Efix   env={}                          => <fix>
D0Eint   env={fact=<fix>}                => 3
  D0Eop2('<=') env={n=3, fact=<fix>}     => false
      D0Eop2('<=') env={n=2, fact=<fix>} => false
          D0Eop2('<=') env={n=1, fact=<fix>} => true
          D0Eif0   env={n=1, fact=<fix>} => 1
      D0Eop2('*')  env={n=2, fact=<fix>} => 2
  D0Eop2('*')  env={n=3, fact=<fix>}     => 6
D0Elets  env={}                          => 6        (type sint, value "6")
```

Each recursive call's environment is `{n=k, fact=<fix>}`: the parameter is
pushed onto the closure's environment, which already contains `fact`. That is
lexical scoping. `d0val_format` turns values into the strings the studio
compares, such as `"6"`, `"true"`, `<lam>`, and `<fix>`.

### 4.5 Compilation

`d0exp_compile` (Python) and `d0exp_compile_js` (JavaScript) share
`_PyCompiler`. It translates the expression into A-normal form: every
intermediate result gets a fresh variable `_vN`, functions become nested
`def`/`function`, `if` assigns one result variable in both branches, and a
runtime prelude supplies lists, options, arrays, lazy values, and printing.
Compiled `fact(3)`:

```python
def _lambda_main():
    def _v1(_a1):
        _v2 = 1
        _v3 = (_a1 <= _v2)
        if _v3:
            _v4 = 1
            _v9 = _v4
        else:
            _v5 = 1
            _v6 = (_a1 - _v5)
            _v7 = _v1(_v6)
            _v8 = (_a1 * _v7)
            _v9 = _v8
        return _v9
    _v10 = 3
    _v11 = _v1(_v10)
    return _v11
```

The JavaScript output has the same shape with `let` and braces. The service
returns generated code as text and never runs it.

### 4.6 JSON-RPC service

`lambda_rpc/jsonrpc.py` validates the JSON-RPC 2.0 envelope: exact members,
`jsonrpc: "2.0"`, string method, object params, valid id, batches of at most
the configured size, and notifications. `service.py` then validates params:
`source` must be a nonblank string of at most 65,536 bytes, unknown params are
rejected, and `target`/`libraries` must come from allowlists. Invalid params
never reach LAMBDA3. `worker.py` runs each call in a fresh spawned process with
a large stack. Once the worker reports ready, the parent waits at most 5 s, then
kills the process (`-32012` timeout). Outcomes map to `-32010` (syntax, with
line/column), `-32011` (type), `-32013` (runtime or recursion depth), and
`-32014` (result too large). Internal failures are logged with a reference ID
and returned without a traceback.

```text
-> {"jsonrpc":"2.0","method":"lambda.interpret","params":{"source":"let double = … double(21) end"},"id":1}
<- {"jsonrpc":"2.0","id":1,"result":{"type":"sint","value":"42"}}
```

### 4.7 Tests for programs, errors, and edge cases

Assign07's own suite, **67 tests, all passing**, re-run on December 7:

- representative programs: arithmetic, factorial, tuples, lists, closures
  formatted as `<lam>`, printed output, and every library;
- errors: distinct syntax and type codes, syntax positions, unbound variables,
  ill-typed programs never evaluated, runtime errors, recursion depth, and a
  slow program killed while the service keeps answering;
- edge cases: source exactly at and one byte over the size limit, malformed
  JSON, deeply nested JSON, batches, notifications, ids preserved, 405/415/413;
- compile output identical to what LAMBDA3 generates, and never executed.

The **15 provided black-box tests** in `assigns/07/TEST` also pass against the
live service. In Assign10, the live studio test runs `fact(5)` → `120`,
`if then` → syntax, `1 + true` → type, and a deliberately wrong expectation.

## 5. Integration, evidence, and limitations

**How saved cases reach LAMBDA3.** A case's `source` and `expected` are stored
as data. On Run, the studio copies the saved collection, sends each copied
source to LAMBDA3, and attaches each result to that copy's case ID and source.
The run summary names the revision it ran, and unsaved form edits are
explicitly not included. The database service never executes LAMBDA: running
untrusted code in the process that holds password verifiers and every user's
data would put both at risk. Execution stays in Assign07's killable worker,
which has no database access.

**Test strategy.** Five layers, 41 tests, all run and passing:

1. HTTP and auth tests on a real temporary SQLite file.
2. Authorization tests with two real accounts across every route.
3. Contract tests comparing the code with `openapi.yaml`.
4. Persistence tests: reopen, a real process kill, and backup/restore.
5. End to end: live servers plus the real browser modules under Node, and real
   LAMBDA3.

Representative tests and what they demonstrate are explained in `TESTING.md`.
Nothing in a success path is mocked. One test uses a spy to count Argon2 calls,
but the real function still runs.

**What has not been checked yet.**

- The bonus checks from a different device on a different network (phone on
  cellular) must be done by hand after the deployment is relaunched.
- Clicking through the actual browser UI is a manual step. The automated
  end-to-end test drives the same JS modules the page uses, not the DOM.

**What could go wrong without each control.**

| Missing control | Consequence |
| --- | --- |
| Owner filter in SQL | Anyone who learns an ID reads or overwrites another user's records |
| CSRF token / Origin check | A malicious page makes a signed-in user's browser delete their programs |
| Session-bound CSRF | A token leaked from one session keeps working after sign-in rotation |
| Server-side session lookup | A stolen or logged-out cookie stays valid forever |
| Argon2id | A database leak exposes passwords to fast offline guessing |
| Throttling | Unlimited online password guessing |
| Transaction around each mutation | A crash leaves half a case update, or a `200` for unsaved data |
| Scrubbing sessions from backups | A restore revives revoked sessions; a backup leak carries live session hashes |
| LAMBDA3 type check before evaluation | Ill-typed programs crash at runtime instead of giving a clear `-32011` |
| Worker process + deadline | One infinite loop hangs the RPC service for everyone |

**Limitations.**

- No email verification, password reset, account recovery, MFA, or account
  deletion; no identity proofing.
- Single process and single host, and backups are local only.
- Users behind one NAT share a throttle key.
- The public deployment is a free PythonAnywhere web app (CPU-second quotas; no off-site monitoring).

**Next improvement.** Account self-deletion: one transaction that removes the
account's programs, collections, cases, sessions, CSRF contexts, and snapshots,
plus a retention rule for how long backups keep a deleted account's verifier.
It is the most important missing user-data right, and the schema's
`ON DELETE CASCADE` foreign keys already make the database side a
single-statement change. The real work is the CSRF-protected route,
re-authentication before deleting, and the backup retention policy.
