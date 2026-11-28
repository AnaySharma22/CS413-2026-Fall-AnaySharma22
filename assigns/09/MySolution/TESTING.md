# Testing notes for Assignment 9

Command, from `assigns/09`:

```text
MySolution\.venv\Scripts\python -m unittest discover -s MySolution/tests -v
```

Observed: **53 tests, all OK**, about 8 seconds on Windows with Python 3.14.0,
Flask 3.1.3, Werkzeug 3.1.9, jsonschema 4.26.0, PyYAML 6.0.4, and Node.js
24.12.0. The same run with `-W error::ResourceWarning` is also clean.

| File | What it drives |
| --- | --- |
| `tests/test_api.py` | The REST API through Flask's HTTP test client, one class per brief item 1–8. Data comes only from the public API. |
| `tests/test_contract.py` | `schema/openapi.yaml` against the implementation. |
| `tests/test_integration.py` | The database plus the **real** Assign07 LAMBDA3 service, with no mock. One test uses live HTTP servers and the browser adapter `static/storage.js` under Node. |
| `tests/studio_flow.mjs` | The studio flow script that the live test runs with Node. |
| `tests/support.py` | Builds an app with a fresh `MemoryStore` per test, and an HTTP helper. |

The live adapter test is skipped (and reported as skipped) if `node` is not
on `PATH`. Everything else needs only the packages in `requirements.txt`.

## Item 1: health, content types, malformed and invalid requests (`T1HealthAndTransport`)

| Test | Behavior checked |
| --- | --- |
| `test_health` | `200`, `application/json`, exactly `{"status": "ok", "version": "1.0"}` |
| `test_wrong_content_type_is_415` | `text/plain`, form encoding, `charset=latin-1`, or no type → `415 invalid_request` |
| `test_json_with_utf8_charset_is_accepted` | `application/json; charset=utf-8` → `201` |
| `test_malformed_or_empty_json_is_400` | `{`, empty body, `nul`, invalid UTF-8 → `400 invalid_request` |
| `test_body_must_be_an_object` | `[]`, `"x"`, `3`, `null` → `400` |
| `test_unknown_route_is_404_json` | unknown paths → `404 record_not_found` JSON |
| `test_unsupported_method_is_405_with_allow` | five method/path pairs → `405` with `Allow` |
| `test_oversized_body_is_413` | body over 1 MiB → `413` JSON |
| `test_unexpected_failure_is_500_without_details` | injected store failure → `500 internal_error`; no exception text or traceback |
| `test_studio_page_is_served` | `/` contains the clear-on-stop notice; the three static files load |

## Item 2: CRUD for programs and collections (`T2ProgramAndCollectionCrud`)

| Test | Behavior checked |
| --- | --- |
| `test_program_create_get_update_delete` | All seven fields, `ETag: "1"`, get equals create, update gives revision 2 and `ETag: "2"`, `created_at` kept, delete `204` with empty body, then `404` |
| `test_description_defaults_to_empty` | omitted description → `""` for programs and collections |
| `test_list_programs_returns_full_records_in_creation_order` | full records, creation order, unchanged after an update, `next_cursor: null` |
| `test_collection_create_list_get_update_delete` | All collection fields, list equals created record, metadata update gives revision 2, delete `204`, then `404` |
| `test_collection_metadata_update_leaves_cases_and_order` | metadata `PUT` leaves cases and their order identical |
| `test_collection_list_entries_include_cases` | list items include ordered cases |

## Item 3: test cases (`T3TestCases`)

| Test | Behavior checked |
| --- | --- |
| `test_add_update_delete_and_order` | three appends in order with distinct IDs. Updating the middle case keeps its ID and position. Deleting it leaves `a, c`. A reload agrees, at collection revision 6 |
| `test_all_three_expected_shapes_round_trip` | value, syntax, and type expectations stored exactly |
| `test_case_ids_are_server_generated` | a client-supplied `id` is rejected |

## Item 4: validation (`T4Validation`)

| Test | Behavior checked |
| --- | --- |
| `test_missing_fields` | each required field missing for programs, collections, and cases → `400` |
| `test_wrongly_typed_fields` | numbers, arrays, and `null` for strings; malformed `expected` → `400` |
| `test_blank_names_and_empty_source` | `""`, spaces, or a tab as a name; `""` as source → `400` |
| `test_names_are_trimmed` | `"  spaced  "` is stored as `"spaced"` |
| `test_oversized_fields` | name, source (ASCII and multibyte), and description one over the limit → `400` with "at most"; exactly at the limit → `201` |
| `test_unknown_fields` | `extra`, `id`, `revision`, `cases`, and extra or wrong members inside `expected` → `400` |
| `test_invalid_query_parameters` | `limit` of `0`, `101`, `abc`, `1.5`, or `-1`; empty or garbage cursor; unknown `page` → `400` |
| `test_capacity_limits` | program, collection, and per-collection case limits → `409 capacity_limit` |

## Item 5: duplicate names, unknown IDs, page and cursor boundaries (`T5NamesIdsAndPages`)

| Test | Behavior checked |
| --- | --- |
| `test_duplicate_names_after_trimming` | `" same "` clashes with `same` for programs and cases; the same case name in another collection is allowed |
| `test_duplicate_name_on_update_is_rejected_and_unchanged` | renaming onto another program or collection name → `409`, record unchanged; renaming to its own name is allowed |
| `test_unknown_ids_are_404_even_without_if_match` | seven routes, with `If-Match` missing or stale → `404` |
| `test_unknown_case_id_is_404_before_428_or_409` | missing case with no, stale, or current `If-Match` → `404`; collection revision unchanged |
| `test_page_boundaries` | five records at `limit=2` → pages of 2, 2, 1, then `null`; `limit=5` → one page; `limit=1` → cursor; empty list |
| `test_cursor_is_bound_to_its_resource` | a programs cursor used on collections → `400` |
| `test_snapshot_keeps_captured_records` | after page one, a create, an update, and a delete. Page two still returns the captured records, the same again on retry. A fresh list shows the new state |
| `test_snapshot_limit_expires_oldest_cursor` | above the snapshot cap the oldest cursor → `400`; the newest still works |

## Item 6: revisions and no partial mutation (`T6RevisionsAndNoPartialMutation`)

| Test | Behavior checked |
| --- | --- |
| `test_each_update_increments_by_one` | revisions 2, 3, 4 and matching `ETag`s |
| `test_stale_update_conflicts_and_leaves_record` | `409 revision_conflict` with `current_revision: 2`; name, source, revision, and `ETag` unchanged |
| `test_stale_delete_conflicts_and_keeps_record` | stale delete of a program or collection → `409`; the record still exists |
| `test_missing_if_match_is_428_for_existing_records` | all seven conditional routes → `428`; a malformed body without `If-Match` is still `428` |
| `test_malformed_if_match_is_400` | `W/"1"`, `*`, `"one"`, `"-1"`, unquoted `1`, `""`, `"1` → `400` |
| `test_case_mutations_use_and_bump_collection_revision` | each append raises the collection revision; a stale append, update, or delete → `409` and nothing changes |
| `test_failed_validation_does_not_mutate` | an invalid update, a duplicate case, or an invalid case leaves the record identical |
| `test_returned_records_are_copies` | changing a returned dict does not change the store |

## Item 7: concurrent updates (`T7Concurrency`)

Threads are released together by a `threading.Barrier`, and each has its own test client.

| Test | Behavior checked |
| --- | --- |
| `test_same_revision_program_updates_exactly_one_wins` | 20 rounds × 4 threads with the same `If-Match` → exactly `[200, 409, 409, 409]`. Final revision 2, and the stored source is the winner's |
| `test_same_revision_case_appends_exactly_one_wins` | 4 appends with the same `If-Match` → one `201`; revision 2 with one case |
| `test_concurrent_creates_with_same_name_create_one` | 4 creates of `dup` → one `201`, three `409` |

## Item 8: delete semantics (`T8DeleteSemantics`)

| Test | Behavior checked |
| --- | --- |
| `test_deleting_collection_removes_its_cases` | collection gone, its case route `404`, list empty; recreating the name starts with no cases |
| `test_editing_or_deleting_program_leaves_case_snapshots` | after editing and deleting the source program, the collection and its case source are byte-for-byte unchanged |

## Item 9: studio-level integration with LAMBDA3

| Test | Behavior checked |
| --- | --- |
| `LiveStudioAdapterTests.test_studio_adapter_end_to_end` | Both services run on real local ports, and Node drives them through `static/storage.js`. A saved program reloads with the same source and `ETag`, and shows up in the list. An edit gives `"2"`. A stale save → `revision_conflict` with `currentRevision: 2`, and the server copy is unchanged. A collection gets six cases, one is updated, one deleted, then it is reloaded (revision 9, five cases in order). The `runCollection` run on LAMBDA3 gives `fact-5` → `value:120`, `syntax` → `error:syntax`, `type` → `error:type`, `wrong-on-purpose` FAIL, `after-failure` PASS, 4 passed and 1 failed, each result with its case ID. A run against a closed port gives 5 `transport:` failures and keeps going |
| `StudioIntegrationTests.test_save_reload_and_run_collection_against_lambda3` | The same flow through Flask test clients: value, syntax, and type expectations pass, and a wrong value fails with `got '4' expected '5'` without stopping the next case |
| `StudioIntegrationTests.test_lambda_launcher_answers_cors_preflight_for_studio_origin` | `serve_lambda.py` answers the browser preflight with `204` and `Access-Control-Allow-Origin` for the studio origin, and sends no allow header to another origin |

## Contract (`ContractTests`)

| Test | Behavior checked |
| --- | --- |
| `test_every_flask_route_is_documented_and_vice_versa` | Flask's `/api/v1` routes and methods equal the OpenAPI paths and operations |
| `test_responses_validate_against_openapi` | real `200/201/204/400/404/405/409/415/428` responses validate against the documented schema for that route and status (jsonschema, Draft 2020-12), and documented `ETag` headers are present |

## Browser check (manual)

Run on November 27, 2026 in Cursor's built-in Chromium browser. The database
ran with `serve.py` on port 8001 and LAMBDA3 with `serve_lambda.py` on port
8000. The page's calls to port 8000 are real cross-origin requests.

| Flow (brief §Integration) | Steps | Observed |
| --- | --- | --- |
| Lifetime notice | Open `/` | Banner: "Database contents are kept in memory only and are cleared when the service process stops." No error box |
| 1. Programs | *New program*, name `fact`, fact(5) source | "Unsaved edits" shown before saving. After *Save program*: "Saved · revision 1", marker gone, `fact` in the list |
| 1. Reload | Navigate to `/` again, click `fact` | The full source comes back at revision 1 |
| 2. Stale revision | A second client saves fact(6) (revision 2); the first client, still at revision 1, edits the description and saves | Red box at the top of the page: "Stale revision: the service has revision 2. Your edits are still here and were not saved…". *Reload server copy* appears and local edits stay in the form. Reloading asks "Replace your local edits with the server copy?" and then shows fact(6) at revision 2 |
| 3. Collection | *New collection*, name `demo-suite`, *Save collection* | `demo-suite (0)`, "Saved · revision 1 · 0 case(s)" |
| 3. Cases | Add `fact5` (value 120), `syntax`, `type`, `wrong` (`2 + 2`, value 5), `after` (`3 * 4`, value 12); update `after`'s description; *Reload from service* | Five cases in order; the update kept `after` in fifth place (revision 7); a reload still shows all five in order |
| 4. Run | *Run collection* | "Running 5 saved case(s) from revision 7…", then `PASS fact5: value:120`, `PASS syntax: error:syntax`, `PASS type: error:type`, `FAIL wrong: got "4" expected "5"`, `PASS after: value:12`, and "4 of 5 passed, 1 failed (collection "demo-suite", revision 7)." No `transport:` failures |
| Console | Errors, uncaught exceptions, rejected promises | None recorded |

Two layout findings were fixed and checked again on the final code. The error
box used to render far down the page, and the results list scrolled inside a
small box. The error now sits at the top and stays visible while scrolling,
and all run results show at once.
