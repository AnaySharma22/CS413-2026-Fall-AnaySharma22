"""Build presentation-script.docx (and PDF via Word if available).

A word-for-word script: read every normal paragraph aloud exactly as written.
Paragraphs in [brackets] are actions, not spoken. The script lives here, not in
PowerPoint speaker notes.

Run from assigns/10/MySolution:
  .venv\\Scripts\\python tools\\build_script_doc.py
"""

from __future__ import annotations

from pathlib import Path

from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.shared import Inches, Pt, RGBColor

ROOT = Path(__file__).resolve().parents[1]
DOCX = ROOT / "presentation-script.docx"
PDF = ROOT / "presentation-script.pdf"

WORDS_PER_MINUTE = 140

# (slide heading, rubric weight or None, paragraphs). "[...]" = action, not spoken.
SECTIONS: list[tuple[str, str | None, list[str]]] = [
    (
        "Slide 1 — Title",
        None,
        [
            "[Camera on, slide 1 full screen.]",
            "Hi, I'm Anay Sharma, and this is my final project for CS413: a "
            "password-authenticated, crash-resilient LAMBDA-studio.",
            "In Assign09, the studio stored LAMBDA programs and test collections "
            "behind a REST API, but there was only one user. For this project I "
            "made it multi-user. Every person now has their own account with a "
            "password, a secure session, and their own private programs and "
            "collections, all stored in a SQLite database that survives restarts "
            "and crashes. When you run a collection, the studio still sends each "
            "test case to the real LAMBDA3 service from Assign07.",
        ],
    ),
    (
        "Slide 2 — Agenda — weighted to the rubric",
        None,
        [
            "[Next slide.]",
            "The talk follows the rubric in order. Each slide title is the "
            "rubric line it covers, and the weights guide how much time I spend, "
            "with LAMBDA3 getting the most.",
        ],
    ),
    (
        "Slide 3 — Architecture, component boundaries, and design choices",
        "8.5%",
        [
            "[Next slide.]",
            "Here's how the system is put together. In the browser there are three "
            "JavaScript modules. auth dot js handles signing in and the CSRF token. "
            "storage dot js makes all of the REST calls. And app dot js is only the "
            "user interface. It never builds a request itself.",
            "Everything is served from one origin by a Flask app. Inside Flask there "
            "are three layers that don't reach into each other. The auth layer owns "
            "passwords, sessions, and CSRF. The library service has the Assign09 "
            "validation rules. And the SQLite store is the only code that writes SQL.",
            "LAMBDA3 runs as a completely separate process, the Assign07 JSON-RPC "
            "service, and it has no access to the database.",
            "The most important rule is that the browser never supplies an owner ID "
            "and never reads the session secret. The server works out who you are "
            "from your session, and that is the only identity the library code ever "
            "sees. And because the library never runs LAMBDA code, and LAMBDA3 never "
            "touches the database, a bug in one of them can't leak data through the "
            "other.",
        ],
    ),
    (
        "Slide 4 — Architecture — request trace and tradeoffs",
        "8.5%",
        [
            "[Next slide.]",
            "To make that concrete, here's what happens when you click Save. "
            "storage dot js sends a PUT request. The browser attaches the session "
            "cookie automatically, and the module adds an If-Match header with the "
            "revision you're editing, plus an X-CSRF-Token header.",
            "On the server, the cookie is hashed and looked up in the sessions "
            "table. If the session is expired or revoked, you get a 401. Next the "
            "server checks that the Origin header is exactly our site, and that the "
            "CSRF token was issued for this exact session. The owner ID comes from "
            "the session row.",
            "Then the store opens one transaction. It finds the program only if it "
            "belongs to you, checks the revision, updates the row, and commits. The "
            "200 response with the new ETag is sent only after the commit returns. "
            "So if the studio says saved, it really is on disk.",
            "Now a few tradeoffs. SQLite is a single file with real transactions and "
            "nothing extra to run, but it means one writer and one machine. I made "
            "sessions durable, so a restart doesn't sign everybody out. The cost is "
            "that backups must not carry live sessions, so the backup tool strips "
            "them out.",
            "For passwords I used Argon2id with the parameters from the brief: 19 "
            "mebibytes of memory, two iterations, and one lane. I measured it on "
            "this laptop at about 29 milliseconds per hash. Stronger settings, 64 "
            "mebibytes and three iterations, took about 150 milliseconds. The "
            "parameters are stored inside each hash, so I can raise them later, and "
            "old hashes get upgraded the next time that person signs in.",
        ],
    ),
    (
        "Slide 5 — Authentication, session security, CSRF, and ownership",
        "12.5%",
        [
            "[Next slide.]",
            "Next is authentication, sessions, CSRF, and ownership. First, there is "
            "no outside identity provider. The app itself owns the usernames, the "
            "password hashes, the sessions, and authorization.",
            "You can register, sign in, sign out, ask who you're signed in as, and "
            "change your password. I was careful not to leak which usernames exist. "
            "Registering a name that's already taken returns exactly the same "
            "success message as a new name, and the password still gets hashed, so "
            "even the timing looks the same. On sign-in, a wrong password and an "
            "unknown username both get the same 401 with the same message. For an "
            "unknown user, the server still runs one Argon2 check against a dummy "
            "hash, so it takes about as long.",
        ],
    ),
    (
        "Slide 6 — Passwords, sessions, and CSRF walkthrough",
        "12.5%",
        [
            "[Next slide.]",
            "Here are the details. A password is normalized to Unicode NFC, it has "
            "to be 15 to 256 characters long, and it's checked against a blocklist "
            "of common passwords before it's hashed. A password that's too long is "
            "rejected before any hashing happens, so nobody can send a huge password "
            "just to burn server CPU.",
            "A session is a 256-bit random token. The database stores only its "
            "SHA-256 hash, so a database leak doesn't hand anyone a working cookie. "
            "The cookie is HttpOnly, so JavaScript can't read it. It's SameSite "
            "Lax, and over HTTPS it's also Secure. Sessions expire after 30 minutes "
            "of inactivity or 12 hours "
            "in total. Signing in replaces any old session the browser had. Changing "
            "your password revokes every session on the account and gives you a "
            "fresh one, all in a single transaction.",
            "For CSRF, every request that changes something needs two things: an "
            "Origin header that exactly matches our site, and an X-CSRF-Token "
            "header. Each token is tied to one session. The sign-in page gets an "
            "anonymous token, which is only good for registering or signing in. "
            "Once you're signed in, your token belongs to your session, and a token "
            "from any other session is rejected.",
            "I found one real bug here while auditing. After a page reload, saving "
            "used to fail, because the reloaded page could only get an anonymous "
            "token. Now, when a signed-in page asks for a token, it gets one bound to "
            "its own session, and there's a test for exactly that case. SameSite "
            "cookies are a second layer on top of this, not the main defense.",
            "Failed sign-ins are throttled per account and per client. After five "
            "failures in fifteen minutes there's a one-second delay, which doubles "
            "up to thirty seconds. An attacker is slowed down, but a real user is "
            "never locked out for long. The client is identified by the actual "
            "network connection, not by a header the client could fake, unless the "
            "server is explicitly told it's behind a trusted proxy, like in the "
            "public deployment. And one test runs a full sign-in flow and scans the "
            "server logs to make sure no password, hash, session token, or CSRF "
            "token ever shows up.",
        ],
    ),
    (
        "Slide 7 — Ownership — authorization after authentication",
        "12.5%",
        [
            "[Next slide.]",
            "Authentication tells the server who you are. Authorization is a "
            "separate check on every single operation: is this record yours?",
            "The owner ID only ever comes from the validated session, never from "
            "the request body, the URL, or a query parameter. In the SQL, every read "
            "and every write includes a condition that the owner ID equals the "
            "signed-in account. Unique names, revision numbers, capacity limits, and "
            "pagination cursors are all per account.",
            "If Bob asks for one of Alice's programs using its real ID, he gets "
            "exactly the same 404 he'd get for an ID that doesn't exist, so he can't "
            "even tell that it exists. The test for this tries nine routes as Bob: "
            "read, update, and delete, plus the nested case routes, all against "
            "Alice's real records. Every one returns 404. Bob's list is empty, and if "
            "he replays Alice's pagination cursor, he gets a 400. Another test checks "
            "that all 13 library routes return 401 without a session. Capacity is "
            "also per user, a thousand programs and a thousand collections each, so "
            "one user can't fill up the database for everybody else.",
        ],
    ),
    (
        "Slide 8 — REST API behavior, database design, durability, and recovery",
        "10.5%",
        [
            "[Next slide.]",
            "Next, the REST API and the database. The library routes behave exactly "
            "like Assign09. Every record has a revision number, which is sent as an "
            "ETag. To update or delete, you send If-Match with the revision you have. "
            "If someone else changed it first, you get a 409 conflict with the "
            "current revision, and the studio keeps your edits and offers to reload "
            "the server copy. If the record doesn't exist, you get a 404 before the "
            "server even looks at If-Match.",
            "The full contract is written up in API dot md and in an OpenAPI file. "
            "A contract test checks that the implemented routes match the documented "
            "ones, and it validates real responses against the schema.",
            "The database is at schema version two. There are tables for accounts, "
            "sessions, CSRF tokens, sign-in attempts, programs, collections, cases, "
            "and pagination snapshots, and every user-owned table has a foreign key "
            "to accounts. When the app opens the database it runs migrations, and a "
            "test upgrades a real version-one database in place.",
            "SQLite runs in write-ahead-log mode with synchronous set to FULL, and "
            "foreign keys are enforced. All SQL is parameterized. Every change "
            "happens inside one transaction, so if a check fails or an error "
            "happens, everything rolls back.",
        ],
    ),
    (
        "Slide 9 — Durability — restart, real crash, backup/restore",
        "10.5%",
        [
            "[Next slide.]",
            "For durability: accounts, library data, and sessions all survive a "
            "restart, and sessions still expire on schedule.",
            "For crash safety I didn't want to fake it with a rollback, so the test "
            "really kills a process. A child process starts a transaction, writes a "
            "row, and then kills the process right in the middle with no cleanup. "
            "When the database is reopened, "
            "the half-finished row is gone, a row that was committed just before is "
            "still there, and SQLite's integrity check says ok.",
            "For backups, the tool uses SQLite's online backup API, so it works "
            "while the server is running. Then it deletes the sessions, CSRF tokens, "
            "sign-in attempts, and pagination snapshots from the copy, and vacuums "
            "it so the deleted data is really gone. That way a backup never holds "
            "anything that could be used as a live session.",
            "Restore runs with the server stopped. It validates the backup file "
            "first, saves a safety copy of the current database, removes leftover "
            "write-ahead-log files, and swaps the new file in atomically. A restore "
            "signs everyone out: the test shows that an old cookie gets a 401 "
            "afterward, while all the data is intact. A corrupt backup file is "
            "rejected, and the live database isn't touched. Backups do still "
            "contain password hashes, so they need to be kept private.",
        ],
    ),
    (
        "Slide 10 — LAMBDA3 implementation walkthrough",
        "23%",
        [
            "[Next slide.]",
            "Now the biggest part: how LAMBDA3 works. LAMBDA3 is the provided "
            "interpreter in the Assign07 LAMBDA3 folder, and I use it unchanged. My "
            "Assign07 service wraps it in JSON-RPC. It validates the request, runs "
            "LAMBDA3 in a separate worker process with a time limit, and turns the "
            "outcome into a JSON-RPC result or error.",
            "Inside LAMBDA3 there's a pipeline. The source text is scanned into "
            "tokens, parsed into a syntax tree, and type checked. Then it's either "
            "evaluated, or compiled to Python or JavaScript.",
            "Everything on the next few slides is real output from a tool I wrote, "
            "the LAMBDA3 trace tool. It calls LAMBDA3's own functions and "
            "records each step, so none of these traces are made up.",
        ],
    ),
    (
        "Slide 11 — LAMBDA3 — scan, parse, expression AST",
        "23%",
        [
            "[Next slide.]",
            "I'll use one running example. It's on the slide: let double equal a "
            "lambda that takes x of type sint and returns x times 2, in double of "
            "21, end.",
            "First comes scanning. The scanner uses a single regular expression with "
            "groups for whitespace, comments, integers, names, and symbols, like the "
            "double arrow or less-than-or-equal. Whitespace and comments are thrown "
            "away. Names that are keywords, like let, lam, and in, become their own "
            "token type, and every token remembers its position in the source for "
            "error messages. You can see the token stream for the example on the "
            "slide.",
            "Next comes parsing. The parser is recursive descent with one token of "
            "lookahead. Precedence comes from the order the functions call each "
            "other. Expression handles lam, fix, if, and let. It calls comparison, "
            "which calls additive, then multiplicative, then unary, then postfix for "
            "function calls, and finally atom for numbers, names, and parentheses. "
            "Because multiplicative is below additive, times binds tighter than "
            "plus. And comparisons don't chain, so a less than b less than c is a "
            "syntax error.",
            "The tree for our example is a let node. It declares double as a lambda "
            "with parameter x of type sint, and the lambda's body is a multiply node "
            "over x and 2. The body of the let is an application node: double "
            "applied to 21.",
            "If parsing fails, the error has a position. For the input 'if then', "
            "LAMBDA3 reports line 1, column 4, 'Expected an expression', and the "
            "service returns error code minus 32010, which means a syntax error.",
        ],
    ),
    (
        "Slide 12 — LAMBDA3 — type checker",
        "23%",
        [
            "[Next slide.]",
            "Then comes type checking. LAMBDA3 uses unification. When it doesn't "
            "know a type yet, it creates a type variable, like t-zero, and "
            "unification fills those variables in as it learns more. There's an "
            "occurs check, so it can never build an infinite type.",
            "Here are the real unifications for the example. x times 2 unifies sint "
            "with sint twice, once for each side, because both sides of times must "
            "be integers. Then for double of 21, it knows double has type sint to "
            "sint. It creates a fresh variable, t-zero, for the result, and unifies "
            "sint to sint with sint to t-zero. That forces t-zero to be sint, so "
            "the whole program has type sint.",
            "A few other rules: an if needs a bool condition, and both branches must "
            "have the same type. A fix, which is a recursive function, can see its "
            "own name inside its body, and that's how recursion type-checks. And let "
            "declarations with type parameters are generalized, so each use can be "
            "at a different type.",
            "Type errors stop a program before it ever runs. For one plus true, "
            "unification fails when it compares bool with sint for the plus "
            "operator. That's a type check error, code minus 32011, and the program "
            "is never evaluated.",
        ],
    ),
    (
        "Slide 13 — LAMBDA3 — evaluation strategy and values",
        "23%",
        [
            "[Next slide.]",
            "Now evaluation. LAMBDA3 is call by value: the function and its argument "
            "are fully evaluated before the call happens. The environment is a "
            "linked list of names and values. Looking up a variable walks from the "
            "innermost binding outward, which gives lexical scoping.",
            "Functions are closures, which means they capture the environment where "
            "they were defined. When a recursive fix function is applied, its "
            "environment is extended with the parameter and also with the function "
            "itself. That's what lets the recursive call find it.",
            "Here's a real trace of factorial of 3. The first call runs with n equal "
            "to 3 and fact bound to the closure. n less than or equal to 1 is false, "
            "so it computes n times fact of 2. That call runs with n equal to 2, and "
            "it calls fact of 1. With n equal to 1, the condition is true, so it "
            "returns 1. Then the results come back up: 1, then 2 times 1 is 2, then "
            "3 times 2 is 6. Finally, the formatting function turns that value into "
            "the string six, which is exactly what the studio compares against a "
            "test's expected value.",
            "Runtime errors, and recursion that goes too deep, come back as code "
            "minus 32013, so they're never confused with syntax or type errors.",
        ],
    ),
    (
        "Slide 14 — LAMBDA3 — compilation and the JSON-RPC service",
        "23%",
        [
            "[Next slide.]",
            "LAMBDA3 can also compile a program to Python or JavaScript. The "
            "compiler uses A-normal form, which means every intermediate result gets "
            "its own fresh variable. For factorial, the function becomes a Python "
            "function called v1. The comparison is stored in v3. The if statement "
            "assigns the same result variable, v9, in both branches, and the "
            "recursive call is v7 equals v1 of v6. The JavaScript output has exactly "
            "the same shape. The service only returns this code as text. It never "
            "runs it.",
            "Around LAMBDA3, my Assign07 service has three layers. The JSON-RPC "
            "layer checks the envelope: the version must be 2.0, the members must be "
            "exact, IDs are copied back, and batches and notifications work. The "
            "service layer checks the parameters: the source must be a non-empty "
            "string of at most 64 kilobytes, and unknown parameters are rejected, so "
            "bad input never reaches LAMBDA3. And the worker runs each call in a "
            "fresh process with a large stack. If a call runs longer than five "
            "seconds, the process is killed, the client gets code minus 32012, and "
            "the service keeps answering other requests.",
            "The Assign07 service has 67 tests of its own, covering example "
            "programs, every error type, and edge cases like source that's exactly "
            "at the size limit. All 67 pass, and the 15 provided black-box tests "
            "pass too.",
        ],
    ),
    (
        "Slide 15 — LAMBDA3 — source-to-result trace",
        "23%",
        [
            "[Next slide.]",
            "Here's the full trace from source to result, the way the studio uses "
            "it. A saved test case holds the double program and expects the value "
            "42. When I click Run, the studio sends a lambda dot interpret request "
            "to the RPC endpoint. The worker parses the source, type checks it as "
            "sint, and evaluates it to 42. The response says type sint, value 42. "
            "The studio compares that with the expected value and marks that case "
            "as passed.",
            "An error case works the same way. One plus true is expected to be a "
            "type error. LAMBDA3 returns code minus 32011, which matches the "
            "expectation, so that case passes too.",
            "The live integration test runs four cases against the real LAMBDA3. "
            "Factorial of 5 gives 120. 'If then' gives a syntax error. One plus true "
            "gives a type error. And one case has a deliberately wrong expectation, "
            "which correctly shows up as a failure. Before a run starts, the studio "
            "makes a deep copy of the cases, so if you edit a case while it's "
            "running, the results still match exactly what was sent.",
        ],
    ),
    (
        "Slide 16 — Integration, test evidence, tradeoffs, and limitations",
        "15.5%",
        [
            "[Next slide.]",
            "Now integration, test evidence, tradeoffs, and limitations. The "
            "end-to-end test starts the real studio server and the real LAMBDA3 "
            "server. It drives them with the same auth dot js and storage dot js "
            "modules that the web page uses, running under Node, with a separate "
            "cookie jar for each simulated browser. It registers, signs in, reloads, "
            "saves, builds a collection, and runs it on LAMBDA3.",
            "It also covers the hard case. You're in the middle of editing, and your "
            "session ends, for example because you changed your password on another "
            "device. Your next save gets a 401. Instead of sending you to another "
            "page, the studio shows a sign-in form right there. Your unsaved edits "
            "stay in the form, and after you sign in again, the save goes through as "
            "revision 2.",
            "The database stores the source code and the expected results, but it "
            "never runs LAMBDA code. That's on purpose: running untrusted code in "
            "the same process that holds everyone's password hashes would be a real "
            "risk. Execution stays in LAMBDA3's separate worker process.",
            "In total there are 41 automated tests. They all pass in about 15 "
            "seconds, and nothing is mocked on a success path. Passwords really go "
            "through Argon2, and LAMBDA3 really runs.",
        ],
    ),
    (
        "Slide 17 — Test evidence — brief items 1–11",
        "15.5%",
        [
            "[Next slide.]",
            "Here's how the tests map to the eleven requirements in the brief. Items "
            "1 through 5, and item 9, cover passwords, sign-in, sessions, secrets, "
            "CSRF, and throttling. Those are in test auth and test hardening, "
            "including the log scan. Items 6 through 8 cover authentication on every "
            "route, isolation between accounts, and the Assign09 rules, and they're "
            "in test library. Item 10, durability, is in test durability, plus the "
            "real crash, backup and restore, and migration tests. Item 11, the "
            "studio flow, is in test integration and the Node end-to-end script. "
            "And test contract checks the code against the OpenAPI file.",
            "To be honest about the gaps: clicking through the real browser "
            "interface is a manual check, because the automated test drives the same "
            "modules but not the page itself. The bonus checks from a phone on a "
            "different network are manual too. The full mapping is in TESTING dot "
            "md.",
        ],
    ),
    (
        "Slide 18 — Limitations, next improvement, and close",
        "15.5%",
        [
            "[Next slide.]",
            "Finally, limitations. Email verification, password reset, multi-factor "
            "authentication, and account deletion are out of scope. It's one process "
            "on one machine with local backups, and people behind the same network "
            "address share a throttling counter. Backups contain password hashes, "
            "but no sessions or tokens.",
            "For the bonus, the studio is deployed publicly over HTTPS as a "
            "hosted Python web app, and the URL is in the README. In that mode "
            "the cookie is Secure, HSTS is turned on, and the only allowed origin "
            "is the exact public URL. The database lives "
            "on persistent disk with a daily backup. LAMBDA3 still runs every "
            "program in its own worker process that gets killed at the time limit.",
            "The next improvement I'd make is account self-deletion, as one "
            "transaction that removes everything you own. The foreign keys already "
            "cascade, so the database part is simple. The real work is re-checking "
            "your password first, and deciding how long backups keep a deleted "
            "account.",
            "To close, here's why each control matters. Without CSRF protection, a "
            "malicious web page could make your browser delete your programs. "
            "Without the owner filter, anyone who learns an ID could read or "
            "overwrite your data. And without transactions, a crash in the middle of "
            "an update could leave a half-written collection, or tell you saved for "
            "data that was never stored. Thanks for watching.",
        ],
    ),
]

DEMO_TITLE = ""
DEMO: list[str] = []


def _is_action(text: str) -> bool:
    return text.startswith("[")


def _spoken_words(paragraphs: list[str]) -> int:
    return sum(len(p.split()) for p in paragraphs if not _is_action(p))


def _minutes(words: int) -> str:
    seconds = round(words / WORDS_PER_MINUTE * 60)
    return f"{seconds // 60}:{seconds % 60:02d}"


def _add_paragraph(doc, text: str) -> None:
    p = doc.add_paragraph()
    p.paragraph_format.space_after = Pt(9)
    run = p.add_run(text)
    if _is_action(text):
        run.italic = True
        run.font.size = Pt(10)
        run.font.color.rgb = RGBColor(0x6B, 0x72, 0x80)
    else:
        run.font.size = Pt(12.5)
        p.paragraph_format.line_spacing = 1.15


def build_docx() -> Path:
    doc = Document()
    section = doc.sections[0]
    section.top_margin = Inches(0.9)
    section.bottom_margin = Inches(0.9)
    section.left_margin = Inches(1.0)
    section.right_margin = Inches(1.0)

    total_words = sum(_spoken_words(body) for _, _, body in SECTIONS)

    title = doc.add_paragraph()
    title.alignment = WD_ALIGN_PARAGRAPH.CENTER
    run = title.add_run("Assign10 presentation script — word for word")
    run.bold = True
    run.font.size = Pt(22)
    run.font.color.rgb = RGBColor(0x1B, 0x2A, 0x4A)

    sub = doc.add_paragraph()
    sub.alignment = WD_ALIGN_PARAGRAPH.CENTER
    sr = sub.add_run(
        f"Anay Sharma  ·  use with final-slides.pptx  ·  about {_minutes(total_words)} "
        f"spoken ({total_words} words at {WORDS_PER_MINUTE} words per minute). "
        f"No live demo — go straight from slide 15 to slide 16."
    )
    sr.font.size = Pt(11)
    sr.font.color.rgb = RGBColor(0x4A, 0x55, 0x68)

    how = doc.add_paragraph()
    hr = how.add_run("How to use this script")
    hr.bold = True
    hr.font.size = Pt(14)
    for line in (
        "Read every normal paragraph aloud exactly as written.",
        "Gray italic text in [brackets] is an action, such as advancing the slide. "
        "Do it, but don't read it.",
        "Advance the slide at each [Next slide.] before you start speaking.",
        "Code on the slides is spelled out the way it is spoken, for example "
        "\"auth dot js\" and \"minus 32010\".",
        "Recording (Assign06 rules): face visible, slides readable, clear audio, "
        "and an accessible link in README.md.",
    ):
        p = doc.add_paragraph(line, style="List Bullet")
        for r in p.runs:
            r.font.size = Pt(11)

    timing = doc.add_paragraph()
    tr = timing.add_run("Time per rubric line")
    tr.bold = True
    tr.font.size = Pt(14)

    groups = [
        ("Opening and agenda", "—", 0, 2),
        ("Architecture, boundaries, design choices", "8.5%", 2, 4),
        ("Authentication, sessions, CSRF, ownership", "12.5%", 4, 7),
        ("REST API, DB design, durability, recovery", "10.5%", 7, 9),
        ("LAMBDA3 walkthrough + source-to-result trace", "23%", 9, 15),
        ("Integration, tests, tradeoffs, limitations", "15.5%", 15, 18),
    ]
    table = doc.add_table(rows=len(groups) + 1, cols=4)
    table.style = "Table Grid"
    for i, h in enumerate(["Rubric line", "Weight", "Slides", "Spoken time"]):
        cell = table.rows[0].cells[i]
        cell.text = h
        for p in cell.paragraphs:
            for r in p.runs:
                r.bold = True
                r.font.size = Pt(10)
    for row_index, (name, weight, start, end) in enumerate(groups, start=1):
        words = sum(_spoken_words(body) for _, _, body in SECTIONS[start:end])
        values = [name, weight, f"{start + 1}–{end}", _minutes(words)]
        for c_i, value in enumerate(values):
            cell = table.rows[row_index].cells[c_i]
            cell.text = value
            for p in cell.paragraphs:
                for r in p.runs:
                    r.font.size = Pt(10)

    for heading, weight, body in SECTIONS:
        if heading.startswith("Slide 10 "):
            doc.add_page_break()
        h = doc.add_paragraph()
        h.paragraph_format.space_before = Pt(14)
        label = heading if not weight else f"{heading}  [{weight}]"
        hrun = h.add_run(label)
        hrun.bold = True
        hrun.font.size = Pt(13)
        hrun.font.color.rgb = RGBColor(0x1B, 0x2A, 0x4A)

        cue = doc.add_paragraph()
        crun = cue.add_run(f"About {_minutes(_spoken_words(body))} spoken")
        crun.italic = True
        crun.font.size = Pt(10)
        crun.font.color.rgb = RGBColor(0x0B, 0x6E, 0x4F)

        for text in body:
            _add_paragraph(doc, text)

    doc.save(DOCX)
    return DOCX


def export_pdf(docx_path: Path, pdf_path: Path) -> bool:
    try:
        import comtypes.client  # type: ignore

        word = comtypes.client.CreateObject("Word.Application")
        word.Visible = False
        doc = word.Documents.Open(str(docx_path))
        # 17 = wdFormatPDF
        doc.SaveAs(str(pdf_path), FileFormat=17)
        doc.Close()
        word.Quit()
        return pdf_path.is_file()
    except Exception:
        pass
    try:
        import win32com.client as win32  # type: ignore

        word = win32.Dispatch("Word.Application")
        word.Visible = False
        doc = word.Documents.Open(str(docx_path))
        doc.SaveAs(str(pdf_path), FileFormat=17)
        doc.Close()
        word.Quit()
        return pdf_path.is_file()
    except Exception as exc:
        print(f"PDF export skipped: {exc}")
        return False


def main() -> None:
    path = build_docx()
    print(f"wrote {path}")
    total = sum(_spoken_words(body) for _, _, body in SECTIONS)
    print(f"spoken words: {total} (~{_minutes(total)} at {WORDS_PER_MINUTE} wpm)")
    if export_pdf(path, PDF):
        print(f"wrote {PDF}")
    else:
        print("docx ready; export the PDF with Word")


if __name__ == "__main__":
    main()
