# AI transcript

I used Cursor as a coding assistant while building Assignment 10. I still
drove the design from the brief, wrote and edited most of the code myself,
and used the AI for scaffolding, spotting edge cases, and cleaning up
docs once the behavior was settled. Assign07’s `lambda3.py` and TEST tree
were left alone; I only wrapped CORS in `serve_lambda.py`.

## Brief / plan

I read Assign10 against my Assign09 work and decided to keep the same REST
shapes and the two-process local setup (studio on `:8001`, LAMBDA3 on
`:8000`). I ruled out Clerk and stuck to app-managed accounts, Argon2id,
HttpOnly cookies, CSRF, and SQLite. I bounced the layering off Cursor
(auth vs library vs store) so I wouldn’t bury ownership checks in the UI.

## Contract

I drafted `API.md` from the Assign09 contract and the new auth routes, then
had Cursor help fill examples and keep `openapi.yaml` in sync. I checked
the awkward cases myself — generic register ack, cross-account 404, stale
`If-Match`, CSRF failure — against what the brief actually asks for.
`POST /rpc` stays the separate Assign07 service.

## Store and auth

I replaced the in-memory store with SQLite and wrote the schema around
accounts, session hashes, CSRF contexts, and the library tables with
`owner_id` on every row. Password path is Argon2id at 19 MiB / t=2 / p=1
after NFC; only SHA-256 of the session cookie is stored. Throttling is per
account key and client key with short lockouts.

When login rotation and password-change revocation felt wrong in manual
testing, I fixed them (revoke the old cookie on login, revoke other
sessions on password change, don’t wipe CSRF for every other tab). Cursor
helped with Windows connection cleanup under an `RLock` and with the backup
scrub so restores don’t revive sessions.

## Routes and UI

I wired register / login / logout / me / password and made every library
route require a session. Pages are `/`, `/signin`, `/register`, `/studio`.
I kept CSRF in `auth.js` (memory only), put cookie + CSRF headers in
`storage.js`, and made `app.js` hold drafts when a save returns 401. I
insisted API 401s stay JSON — no HTML redirect for XHR.

## Tests

I grew the suite against brief items 1–11 as I implemented each piece, not
as a final dump. Helpers shorten idle / throttle settings only in the tests
that need them. On Windows I had to close DB connections before deleting
temp dirs; that came out of real failures I hit locally.

Going back through the brief with a fine comb, I caught more bugs myself
and used Cursor to help write regressions: session-bound CSRF after reload,
sessions leaking into backups, open redirect on `?next=`, full-page
re-auth losing drafts, forged `X-Forwarded-For`, hashing oversized
passwords, missing password-change throttle, lockouts that didn’t escalate,
and a crash test that only faked a rollback. The suite ended at 41. I also
added log scanning, OpenAPI contract checks, a Node flow that drives the
real `auth.js` / `storage.js`, and a v1→v2 migration test. Argon2 came out
around 29 ms on my machine; the LAMBDA3 traces in the write-up are from a
live Assign07 run I captured.

## Docs, slides, recording, bonus

I wrote README / TESTING / EXPLANATION against what I actually measured and
ran, and used Cursor mainly to tighten wording and keep numbers consistent.
Slides are `final-slides.pptx` / `.pdf`. I recorded Assign06-style with the
webcam on; the spoken cue sheet stayed on my laptop and isn’t submitted.

For the public bonus I picked PythonAnywhere, set up the web app, and kept
`wsgi.py` + `PYTHONANYWHERE.md` for how it’s hosted. I verified from outside
my LAN, including on my phone over cellular; results are in `TESTING.md`.

## Review

Before calling it done I walked each brief auth / ownership / durability /
studio item against a named test or a written limitation. A green Assign09
suite wasn’t enough — I re-checked library routes for session + ownership,
and item 11 needed a real LAMBDA3 path plus proof that drafts survive a 401.
