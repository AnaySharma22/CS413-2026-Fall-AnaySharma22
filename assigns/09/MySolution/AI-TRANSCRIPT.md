# AI transcript

AI system: Cursor, in this repository.

I worked through Assignment 9 in pieces: the brief and contract, the
in-memory store and Flask REST layer, the studio adapter and demo page, the
tests (including Assign07 integration), and the documents. Each section is the
part of the discussion that changed the work, followed by what I kept.

## 1. Reading the brief

**Me:** Next midterm-scale assignment after Assign08. Due Monday, November 30.
Build an in-memory REST database for LAMBDA-studio: programs, collections, and
embedded cases. No SQLite, files, or browser storage for the required DB. The
service must not run LAMBDA; the studio calls Assign07 for interpret and
typecheck. Revisions use `ETag` / `If-Match`, with 404 before 428, and list
pages use snapshot cursors.

**Assistant:** Separate HTTP, validation, service, and store. Write `API.md`
and OpenAPI before routes. Studio needs a storage adapter so UI code does not
spread URLs and headers. Dual servers: DB on `:8001`, LAMBDA3 on `:8000`.

**What I kept:** that layering, the port split, and the plan to finish the API
and service before the page and tests.

## 2. Contract first

**Me:** `API.md` needs the route table, error envelope with stable codes,
expected tagged shapes (`value` / `error` with `syntax` or `type`), limits,
pagination snapshot rules, and revision behavior. Also OpenAPI under
`schema/`.

**Assistant:** Strong ETag as a quoted decimal revision. Names trimmed and
unique per kind (or per collection for cases). Unknown request fields rejected.
Capacity and body size return useful codes (`capacity_limit`,
`invalid_request`).

**What I kept:** `API.md` and `schema/openapi.yaml` with those rules, written
before the Flask handlers.

## 3. In-memory store and REST

**Me:** Implement `MemoryStore` with an `RLock`, UUID ids, deepcopy returns,
and snapshot tokens for list cursors so later creates do not appear on an
already-started page. `DatabaseService` validates then mutates.
`create_app` maps every required route and returns JSON errors.

**Assistant:** Parse `If-Match` only after confirming the record exists so a
missing id is always 404. Content-Type must be JSON for bodies. Serve the demo
UI from `/` and `/static/`.

**Me:** Keep `_json_body` and `parse_if_match` small. Do not put business rules
in the route functions beyond calling the service.

**What I kept:** `studio_db/{config,errors,validate,store,service,app}.py` and
`serve.py` on port 8001 with a process-lifetime warning in the banner text.

## 4. Studio adapter and workflows

**Me:** `static/storage.js` is the only place that knows REST paths, ETags, and
error codes. `app.js` owns programs, collections, cases, dirty state, and stale
reload. Running a collection snapshots each case id/source/expected before
calling Assign07 so an edit mid-run cannot mislabel a result.

**Assistant:** Map LAMBDA3 `-32010` / `-32011` to syntax / type. Value
expectations compare the formatted `result.value` exactly. One failed case
must not stop the rest. Show unsaved edits and the clear-on-stop notice.

**What I kept:** `storage.js`, `app.js`, `index.html`, and `app.css` with those
flows.

## 5. Tests for items 1–9

**Me:** HTTP tests through Flask’s test client. Cover health and content types,
CRUD, case order, validation and duplicates, revisions and 428, concurrent
same-revision updates (exactly one 200 and one 409), delete semantics, and
snapshot pagination. Integration test saves a program, builds a collection with
a success case and a syntax-error case, and runs both against real Assign07
LAMBDA3.

**Assistant:** Import `lambda_rpc.create_app` from `assigns/07/MySolution` for
the integration test. Mirror the pass/fail rules from `storage.js` in Python so
the documented client behavior is what the suite checks.

**What I kept:** `tests/support.py`, `tests/test_api.py`,
`tests/test_integration.py`.

## 6. Documents and verify

**Me:** `README.md` with setup, unittest and `serve.py` commands, architecture
diagram, limits, and curl examples. `TESTING.md` maps brief items 1–9 to test
names and records the run. This transcript stays section by section.

**Me:** Create `.venv`, install Flask from `requirements.txt`, run
`python -m unittest discover -s MySolution/tests -v` from `assigns/09`. Twelve
tests passed in about 1.2 seconds. Do not commit until asked.

**What I kept:** the first versions of `README.md`, `TESTING.md`,
`requirements.txt`, and `.gitignore`.

## 7. Second pass against the brief

**Me:** Check everything against the brief again, line by line, before I
submit. I want every requirement met, not just a green suite.

**Assistant:** The serious gap is the browser run. The page is served from port
8001 and calls LAMBDA3 on port 8000. That is a cross-origin request with a JSON
body, so the browser sends a preflight `OPTIONS` first. Assign07 sends no CORS
headers, so a real browser would block every case. The twelve tests missed it
because they called LAMBDA3 through Flask's in-process test client.

**Me:** Don't edit Assign07, and don't route LAMBDA traffic through the
database, which must not touch LAMBDA. Add a launcher in this assignment that
imports the Assign07 app unchanged and only adds the preflight answer and
`Access-Control-Allow-Origin` for the studio origins.

**What I kept:** `serve_lambda.py`, a test that the preflight is answered for
the studio origin and refused for another, and README instructions to start
LAMBDA3 with it.

**Assistant:** Smaller contract gaps:

- A missing case ID with a missing or stale `If-Match` returned 428 or 409.
  The brief says a missing record is 404 whatever `If-Match` says.
- Request bodies were parsed before the record and `If-Match` checks.
- `If-Match: 1` without quotes was accepted.
- Unknown query parameters were ignored.
- Every first list page stored a snapshot that was never freed.
- The OpenAPI file documented no error responses.

**Me:** Fix all of them. Check order: record exists (404), then `If-Match`
(428, or 400 if malformed), then the body, then the revision inside the lock.
Only store a snapshot when there is a second page, cap the number of snapshots
at 1,000 with the oldest discarded first, and document the cap. Make `If-Match`
strictly a quoted decimal. Reject unknown query parameters. List in creation
order using dict insertion order instead of sorting by timestamp, since two
records can share a millisecond. Add a `Store` protocol so the storage
interface is explicit. Source only has to be nonempty, as the brief says,
rather than also rejecting whitespace.

**What I kept:** the reordered `service.py` with lazy body loading,
`interface.py`, the store changes, a full rewrite of `API.md`, and an OpenAPI
file with every error status per route.

**Me:** In the studio, collection names were generated instead of typed, the
collection reload only appeared after a conflict, open actions had no error
handling, and the run showed no summary. Fix those, add unsaved markers for the
collection and case forms, confirm before discarding edits, and show `N of M
passed`.

**What I kept:** the revised `app.js` and `index.html`, and `runCollection` in
`storage.js`, so the page and the tests share one run path.

**Me:** Item 9 should exercise the real adapter, not a Python copy of it. Start
both services on real ports and drive them through `storage.js`.

**Assistant:** `tests/studio_flow.mjs` imports `static/storage.js` under Node
and walks the whole flow against live servers. It saves and reloads a program,
hits a stale save, builds a collection, edits and deletes a case, and runs the
collection on LAMBDA3. It also points one run at a closed port. The Python test
starts both servers on free ports and checks the JSON the script prints.

**Me:** Also check the OpenAPI file against the code, so the two cannot drift.

**What I kept:** `tests/test_contract.py`. It checks that the routes in Flask
and in `openapi.yaml` are the same set, and it validates real success and error
responses against the documented schemas with jsonschema. I also kept the API
tests regrouped into one class per brief item, with the new cases: 405, 413,
500, wrong types, oversized fields, duplicate renames, missing case IDs, cursor
boundaries, snapshots that keep updated and deleted records, stale deletes, and
races of four threads.

**Me:** Run everything. Fifty-three tests passed in about 8 seconds with
resource warnings turned into errors. Then start both servers and walk through
the page in a browser, which is recorded in `TESTING.md`. Still no commit until
I ask.

## Review process

I read each module against the brief's contract rules and the route table,
checked each error path in the tests against `API.md`, and compared the run
results in the browser with the tests. I did not accept a test as evidence for
item 9 until it went through the same adapter and the same HTTP path the
browser uses.
