# Assignment 9: an in-memory database service for LAMBDA-studio

A REST API under `/api/v1` stores named LAMBDA programs and ordered test
collections in the memory of the service process. A small studio page served
by the same process saves, reloads, and edits them, and runs a collection by
sending each saved case to the Assign07 LAMBDA3 JSON-RPC service.

**The database is process memory only.** Records survive browser reloads while
the service runs and are gone when it stops. Nothing is written to files,
SQLite, or browser storage. The studio page says so in a banner.

The database never parses, type-checks, or interprets LAMBDA. Only LAMBDA3
does that.

Developed and tested on Windows with Python 3.14.0, Flask 3.1.3, Werkzeug
3.1.9, jsonschema 4.26.0, PyYAML 6.0.4, and Node.js 24.12.0. Python 3.12 or
later is required. Node is used by one test only (see Testing).

## Setup

From `assigns/09/MySolution`:

```text
python -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt
```

On a POSIX shell the interpreter is `.venv/bin/python`. `requirements.txt`
lists Flask for the service, plus jsonschema and PyYAML for the OpenAPI
contract test. Do not commit the virtual environment.

Collection runs and the integration tests import the Assign07 service from
`assigns/07/MySolution` unchanged. It needs only Flask at run time, so this
virtual environment is enough.

## Commands

All commands run from `assigns/09`.

Tests (53, all passing):

```text
MySolution\.venv\Scripts\python -m unittest discover -s MySolution/tests -v
```

Start the database and the studio page (terminal 1):

```text
MySolution\.venv\Scripts\python MySolution\serve.py
```

```text
Studio database UI  http://127.0.0.1:8001/
REST API base       http://127.0.0.1:8001/api/v1
Data is in-memory and clears when this process stops.
```

Start LAMBDA3 for collection runs (terminal 2):

```text
MySolution\.venv\Scripts\python MySolution\serve_lambda.py
```

```text
LAMBDA3 JSON-RPC service on http://127.0.0.1:8000/rpc
CORS allowed for: http://127.0.0.1:8001, http://localhost:8001
```

`serve_lambda.py` imports the Assign07 app unchanged and adds only CORS
headers. The studio page comes from port 8001 and calls port 8000, so the
browser needs `Access-Control-Allow-Origin` on `/rpc`. Assign07's own
`serve.py` does not send it. Both launchers accept `--host` and `--port`.
`serve_lambda.py` also accepts `--time-limit`, which defaults to Assign07's
5 seconds.

Open `http://127.0.0.1:8001/`. Stop either process with Ctrl+C.

## Architecture

```mermaid
flowchart LR
  subgraph Browser["Browser: LAMBDA-studio page"]
    UI["app.js<br/>programs, collections, cases,<br/>unsaved edits, conflicts, run view"]
    Adapter["storage.js<br/>createStorageAdapter (REST)<br/>runCollection (JSON-RPC)"]
    UI --> Adapter
  end
  subgraph DB["Database service :8001 (serve.py)"]
    Routes["app.py<br/>Flask routes, JSON, ETag, errors"]
    Service["service.py + validate.py<br/>rules, check order, validation"]
    Store["store.py MemoryStore<br/>dicts + RLock + list snapshots"]
    Routes --> Service --> Store
  end
  subgraph L3["LAMBDA3 service :8000 (serve_lambda.py)"]
    RPC["Assign07 lambda_rpc<br/>lambda.interpret / lambda.typecheck"]
  end
  Adapter -- "REST /api/v1" --> Routes
  Adapter -- "JSON-RPC POST /rpc (CORS)" --> RPC
```

The same picture without Mermaid:

```text
 Browser studio (app.js)
        |
        v
 storage adapter (storage.js) ----- JSON-RPC POST /rpc ----> LAMBDA3 service :8000
        |                                                    (Assign07, via serve_lambda.py)
        | REST /api/v1
        v
 Flask routes (app.py) -> DatabaseService (service.py, validate.py) -> MemoryStore (store.py)
                                Database service :8001, no LAMBDA execution
```

| Module | Role |
| --- | --- |
| `studio_db/app.py` | HTTP only: routes, Content-Type checks, JSON bodies, `ETag`, error envelope |
| `studio_db/service.py` | Business operations and check order (404, then 428, then body) |
| `studio_db/validate.py` | Request fields, expected shapes, query parameters, limits |
| `studio_db/interface.py` | `Store` protocol, the replaceable storage interface |
| `studio_db/store.py` | `MemoryStore`: the required in-memory backend, lock, revisions, snapshot cursors |
| `studio_db/errors.py` | `ApiError` and the stable error codes |
| `studio_db/config.py` | Limits and API version |
| `static/storage.js` | Studio adapter: every REST path, header, and error code; LAMBDA3 calls and result comparison |
| `static/app.js`, `index.html`, `app.css` | Studio workflows. No URLs or headers outside the adapter |
| `serve.py` | Database + studio entry point (port 8001) |
| `serve_lambda.py` | Assign07 LAMBDA3 with CORS for the studio (port 8000) |
| `API.md`, `schema/openapi.yaml` | The contract and OpenAPI 3.1 schemas |
| `tests/` | API, contract, and integration tests |

## Limits

| Limit | Value |
| --- | --- |
| HTTP request body | 1 MiB (`413`) |
| `source` | 1 to 65,536 UTF-8 bytes |
| `name` | 1 to 128 characters after trimming |
| `description` | up to 1,024 characters |
| `limit` query parameter | 1 to 100, default 50 |
| Cases per collection | 100 |
| Programs, collections | 1,000 each |
| Live list snapshots | 1,000 (oldest discarded first) |

`API.md` has the full contract: fields, expected-outcome shapes, uniqueness,
revisions, pagination snapshots, error codes, and examples.

## Examples

The endpoint is `http://127.0.0.1:8001/api/v1`. These use `curl.exe` so
PowerShell does not substitute `Invoke-WebRequest`; drop the `.exe` on POSIX.
Single quotes keep the JSON intact in PowerShell 7 and POSIX shells. Add `-i`
to see the `ETag` header.

Health:

```text
curl.exe -s http://127.0.0.1:8001/api/v1/health
```

```json
{"status": "ok", "version": "1.0"}
```

Create a program (response `201`, `ETag: "1"`):

```text
curl.exe -s -i -H "Content-Type: application/json" -d '{"name":"fact","source":"1 + 2"}' http://127.0.0.1:8001/api/v1/programs
```

List, then get by the returned `id`:

```text
curl.exe -s "http://127.0.0.1:8001/api/v1/programs?limit=50"
curl.exe -s -i http://127.0.0.1:8001/api/v1/programs/<id>
```

Update with the current revision (response `200`, `ETag: "2"`). Sending
`"1"` again afterwards gives `409 revision_conflict` with `current_revision: 2`:

```text
curl.exe -s -i -X PUT -H "Content-Type: application/json" -H 'If-Match: "1"' -d '{"name":"fact","source":"2 + 2"}' http://127.0.0.1:8001/api/v1/programs/<id>
```

Delete (response `204`):

```text
curl.exe -s -i -X DELETE -H 'If-Match: "2"' http://127.0.0.1:8001/api/v1/programs/<id>
```

Collection and case:

```text
curl.exe -s -i -H "Content-Type: application/json" -d '{"name":"demo-suite"}' http://127.0.0.1:8001/api/v1/collections
curl.exe -s -i -H "Content-Type: application/json" -H 'If-Match: "1"' -d '{"name":"sum","source":"1 + 1","expected":{"kind":"value","value":"2"}}' http://127.0.0.1:8001/api/v1/collections/<collection-id>/cases
```

In Windows PowerShell 5.1, quotes inside native-command arguments are stripped.
If a header or body arrives without its quotes, use PowerShell 7 or a POSIX
shell.

## Studio workflows

On `http://127.0.0.1:8001/`:

1. **Programs:** the list loads on open. *New program*, type, then *Save
   program* creates it. Click a name to open it, edit, and save; the
   revision shown increases by one.
2. **Stale revisions:** saving with an old revision shows *Stale revision: the
   service has revision N* and a *Reload server copy* button. Your edits stay
   in the form and nothing is overwritten. Reloading asks before replacing
   local edits.
3. **Collections and cases:** *New collection*, enter a name, then *Save
   collection*. Add cases with name, source, and an expected value, syntax
   error, or type error. Click a case to edit it with *Update case* or remove
   it with *Delete case*. *Reload from service* fetches the collection again.
4. **Run collection:** each saved case goes to LAMBDA3 in order. Value cases
   use `lambda.interpret`; error cases use `lambda.typecheck`. Each case gets
   a PASS or FAIL line, followed by a summary such as `4 of 5 passed, 1
   failed`. A failing case, a timeout, or an unreachable LAMBDA3 never stops
   the remaining cases. The run works on a deep copy of the cases taken when
   it starts, and every result carries that case's ID and source. Edits made
   during the run cannot change or mislabel a result.
5. **Unsaved edits:** program, collection, and case forms each show an
   *Unsaved … edits* marker. Switching records or leaving the page asks before
   discarding them. The banner states that data is cleared when the service
   stops.

## Limitations

- Single-user and local; no authentication. The service binds to `127.0.0.1`.
- Data and cursors last only as long as the process. There is no
  export/import.
- The development server (`threaded=True`) is fine for local use. A
  multi-process deployment would need a shared store behind the same `Store`
  interface, since each process would otherwise have its own memory.
- The studio is a small demonstration client, not the full Assign03
  interface.
