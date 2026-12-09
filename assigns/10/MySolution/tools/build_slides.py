"""Build final-slides.pptx with rubric-aligned titles (no speaker notes).

Spoken script lives in presentation-script.docx / .pdf
(see tools/build_script_doc.py), not in PowerPoint notes.

Run from assigns/10/MySolution:
  .venv\\Scripts\\python tools\\build_slides.py
"""

from __future__ import annotations

from pathlib import Path

from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.enum.shapes import MSO_SHAPE
from pptx.enum.text import PP_ALIGN
from pptx.util import Inches, Pt

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "final-slides.pptx"

# Widescreen
SLIDE_W = Inches(13.333)
SLIDE_H = Inches(7.5)

NAVY = RGBColor(0x1B, 0x2A, 0x4A)
INK = RGBColor(0x1A, 0x1A, 0x1A)
MUTED = RGBColor(0x4A, 0x55, 0x68)
ACCENT = RGBColor(0x0B, 0x6E, 0x4F)
WHITE = RGBColor(0xFF, 0xFF, 0xFF)
LIGHT = RGBColor(0xF4, 0xF6, 0xF8)


def _set_run(run, *, size=20, bold=False, color=INK, font="Calibri"):
    run.font.size = Pt(size)
    run.font.bold = bold
    run.font.color.rgb = color
    run.font.name = font


def _fill(shape, color):
    shape.fill.solid()
    shape.fill.fore_color.rgb = color
    shape.line.fill.background()


def add_background(slide, color=LIGHT):
    shape = slide.shapes.add_shape(
        MSO_SHAPE.RECTANGLE, Inches(0), Inches(0), SLIDE_W, SLIDE_H
    )
    _fill(shape, color)


def add_title_bar(slide, title: str, weight: str | None = None):
    bar = slide.shapes.add_shape(
        MSO_SHAPE.RECTANGLE, Inches(0), Inches(0), SLIDE_W, Inches(1.15)
    )
    _fill(bar, NAVY)
    box = slide.shapes.add_textbox(Inches(0.55), Inches(0.28), Inches(10.5), Inches(0.7))
    tf = box.text_frame
    tf.word_wrap = True
    p = tf.paragraphs[0]
    run = p.add_run()
    run.text = title
    _set_run(run, size=28, bold=True, color=WHITE, font="Calibri")
    if weight:
        wbox = slide.shapes.add_textbox(Inches(10.6), Inches(0.35), Inches(2.4), Inches(0.5))
        wp = wbox.text_frame.paragraphs[0]
        wp.alignment = PP_ALIGN.RIGHT
        wr = wp.add_run()
        wr.text = weight
        _set_run(wr, size=14, bold=True, color=RGBColor(0xA8, 0xF0, 0xD0))


def add_bullets(slide, lines: list[str], *, top=1.4, left=0.7, width=12.0, size=22):
    box = slide.shapes.add_textbox(Inches(left), Inches(top), Inches(width), Inches(5.6))
    tf = box.text_frame
    tf.word_wrap = True
    for i, line in enumerate(lines):
        level = 0
        text = line
        if line.startswith("  "):
            level = 1
            text = line.strip()
        p = tf.paragraphs[0] if i == 0 else tf.add_paragraph()
        p.level = level
        p.space_after = Pt(10)
        run = p.add_run()
        run.text = text
        _set_run(run, size=size - (2 if level else 0), color=INK)


def title_slide(prs, title, subtitle):
    slide = prs.slides.add_slide(prs.slide_layouts[6])  # blank
    add_background(slide, NAVY)
    box = slide.shapes.add_textbox(Inches(0.8), Inches(2.2), Inches(11.5), Inches(1.5))
    p = box.text_frame.paragraphs[0]
    run = p.add_run()
    run.text = title
    _set_run(run, size=40, bold=True, color=WHITE)
    sub = slide.shapes.add_textbox(Inches(0.8), Inches(4.0), Inches(11.5), Inches(1.5))
    sp = sub.text_frame.paragraphs[0]
    sr = sp.add_run()
    sr.text = subtitle
    _set_run(sr, size=20, color=RGBColor(0xC5, 0xD0, 0xE0))
    return slide


def content_slide(prs, title, bullets, weight=None, size=22):
    slide = prs.slides.add_slide(prs.slide_layouts[6])
    add_background(slide, LIGHT)
    add_title_bar(slide, title, weight)
    add_bullets(slide, bullets, size=size)
    return slide


def build():
    prs = Presentation()
    prs.slide_width = SLIDE_W
    prs.slide_height = SLIDE_H

    # --- 1 Title ---
    title_slide(
        prs,
        "Password-Authenticated,\nCrash-Resilient LAMBDA-studio",
        "CS413 Assign10 final project  ·  Anay Sharma\n"
        "Explanation 70%  ·  Implementation 30%  ·  ~18 minutes",
    )

    # --- 2 Agenda ---
    content_slide(
        prs,
        "Agenda — weighted to the rubric",
        [
            "Architecture, boundaries, design choices",
            "Authentication, sessions, CSRF, ownership",
            "REST API, database design, durability, recovery",
            "LAMBDA3 walkthrough + source-to-result trace",
            "Integration, test evidence, tradeoffs, limitations",
        ],
    )

    # --- 3 Architecture ---
    content_slide(
        prs,
        "Architecture, component boundaries, and design choices",
        [
            "Browser: auth.js (CSRF/auth) · storage.js (REST) · app.js (UI)",
            "Same origin :8001 — Flask app owns pages + versioned API",
            "Auth layer ≠ library service ≠ SQLite store",
            "LAMBDA3 on :8000/rpc — separate process; no account access",
            "Boundary rule: browser never supplies owner ID or session secret",
        ],
        weight="8.5%",
    )

    # --- 4 Trace + tradeoffs ---
    content_slide(
        prs,
        "Architecture — request trace and tradeoffs",
        [
            "Trace: Save → storage.js PUT + cookie + If-Match + CSRF token",
            "  → session hash lookup → Origin + session-bound CSRF → owner ID",
            "  → one transaction: owner/revision checks → update → commit → 200 + ETag",
            "Tradeoffs: SQLite (transactional, one file) vs one writer, one host",
            "  Durable session hashes survive restart → scrubbed from backups",
            "  Argon2id 19 MiB / t=2 / p=1: measured 28.8 ms (64 MiB/t=3: 153 ms)",
        ],
        weight="8.5%",
    )

    # --- 5 Auth overview ---
    content_slide(
        prs,
        "Authentication, session security, CSRF, and ownership",
        [
            "App-managed accounts — no Clerk / no external IdP",
            "Register · login · logout · me · password change",
            "Generic register ack; generic login failures (no user oracle)",
            "HttpOnly session cookie + synchronizer CSRF + Origin check",
            "Authorization ≠ authentication: every row scoped by account id",
        ],
        weight="12.5%",
    )

    # --- 6 Passwords sessions CSRF ---
    content_slide(
        prs,
        "Passwords, sessions, and CSRF walkthrough",
        [
            "Password: NFC → length 15–256 → blocklist → Argon2id (params stored)",
            "Session: 256-bit opaque token; DB stores SHA-256 only",
            "  Cookie: HttpOnly, SameSite=Lax, Path=/; Secure when HTTPS",
            "  Idle 30m · absolute 12h · rotate on login & password change",
            "CSRF: token bound to one session (anonymous only for register/login)",
            "  Page reload → GET /auth/csrf returns a token for that session",
            "Throttle: account + TCP-peer keys; 5 fails → 1 s doubling to 30 s",
        ],
        weight="12.5%",
    )

    # --- 7 Ownership ---
    content_slide(
        prs,
        "Ownership — authorization after authentication",
        [
            "Owner ID comes only from the validated session — never from the body",
            "Lists, uniqueness, revisions, capacity, cursors: all per-account",
            "Cross-account get/update/delete → same 404 as unknown id",
            "Cursor tokens embed owner; another account cannot replay them",
            "Hiding UI controls is not authorization",
        ],
        weight="12.5%",
    )

    # --- 8 REST + DB ---
    content_slide(
        prs,
        "REST API behavior, database design, durability, and recovery",
        [
            "Assign09 semantics kept: ETag / If-Match, revisions, snapshots",
            "Check order: missing record 404 before missing If-Match 428",
            "Schema: accounts, sessions, CSRF contexts, auth attempts,",
            "  programs, collections, cases, list snapshots — all foreign-keyed to accounts",
            "SQLite: WAL, full sync, foreign keys; migrate on open",
            "Successful HTTP mutation ⇒ committed transaction (response after commit)",
            "Contract test: real responses validated against the OpenAPI schema",
        ],
        weight="10.5%",
    )

    # --- 9 Durability ---
    content_slide(
        prs,
        "Durability — restart, real crash, backup/restore",
        [
            "Accounts, library rows, sessions survive restart (until expiry)",
            "Crash test: kill a child process mid-transaction",
            "  → uncommitted row gone, committed row kept, integrity check ok",
            "Backup: SQLite backup API → drop sessions/CSRF/throttle → vacuum",
            "Restore: validate → safety copy → drop stale WAL → atomic swap",
            "  Restore signs everyone out; old cookie → 401, data intact",
        ],
        weight="10.5%",
    )

    # --- 10 LAMBDA3 overview ---
    content_slide(
        prs,
        "LAMBDA3 implementation walkthrough",
        [
            "Largest explanation weight — leave ~6 minutes here",
            "Provided engine in Assign07 LAMBDA3 (unchanged)",
            "Assign07 JSON-RPC wraps it: validate → worker process → map errors",
            "Pipeline: source → tokens → AST → type check → evaluate / compile",
            "Every trace on the next slides is real output of the LAMBDA3 trace tool",
            "Studio stores source + expected; Run sends copies to POST /rpc",
        ],
        weight="23%",
    )

    # --- 11 Scan + parse ---
    content_slide(
        prs,
        "LAMBDA3 — scan, parse, expression AST",
        [
            "Source: let double = lam (x: sint) => x * 2 in double(21) end",
            "Scanner: one regex (int, name, symbol); keywords become their own kind",
            "  let name:double = lam ( name:x : name:sint ) => name:x * int:2 in …",
            "Parser: recursive descent, one-token lookahead; precedence by call chain",
            "  expression → comparison → additive → multiplicative → unary → postfix → atom",
            "AST: let-binding double = lam(x: sint, x * 2) in double(21)",
            "if then → syntax error line 1 col 4 → RPC -32010",
        ],
        weight="23%",
        size=19,
    )

    # --- 12 Typecheck ---
    content_slide(
        prs,
        "LAMBDA3 — type checker",
        [
            "Type solver: unification over type variables, with occurs check",
            "Real unifications for double(21):",
            "  sint = sint [*]  ×2          (x : sint, 2 : sint)",
            "  sint -> sint = sint -> t0    [function application]",
            "  sint = t0                   → type: sint",
            "if: cond = bool, branches equal · fix f: binds f : A → B in its body",
            "let [T]: generalized to a scheme, fresh instance at each use",
            "1 + true → bool = sint [+] → type error → -32011, never evaluated",
        ],
        weight="23%",
        size=19,
    )

    # --- 13 Eval ---
    content_slide(
        prs,
        "LAMBDA3 — evaluation strategy and values",
        [
            "Evaluate: call-by-value; environment is a linked list of bindings",
            "Closures (lam / fix) capture their defining environment",
            "Apply: body runs in closure env + param (+ f itself for fix)",
            "Real trace, fact(3) with fix:",
            "  env={n=3, fact=<fix>}  n <= 1 → false → n * fact(2)",
            "  env={n=2, fact=<fix>}  → n * fact(1);  env={n=1, …} → 1",
            "  returns 1 → 2 → 6 · formatted value \"6\"",
            "Runtime faults / recursion depth → -32013 (not syntax/type)",
        ],
        weight="23%",
        size=19,
    )

    # --- 14 Compile + RPC ---
    content_slide(
        prs,
        "LAMBDA3 — compilation and the JSON-RPC service",
        [
            "Compile to Python or JS: A-normal form, every intermediate is a fresh temp",
            "  def v1(a1): v2 = 1; v3 = (a1 <= v2); if v3: … v7 = v1(v6)",
            "  Same shape in JavaScript; code is returned, never executed",
            "JSON-RPC: envelope checks, batches, notifications, ids preserved",
            "Service: source ≤ 65,536 bytes, no unknown params → never reaches LAMBDA3",
            "Worker: fresh spawned process, large stack, killed at 5 s → -32012",
            "Assign07: 67 tests OK + 15 provided black-box tests OK",
        ],
        weight="23%",
        size=19,
    )

    # --- 15 Trace ---
    content_slide(
        prs,
        "LAMBDA3 — source-to-result trace",
        [
            "Studio case: source double(21) program, expected {kind: value, \"42\"}",
            "  → POST /rpc lambda.interpret → worker → parse → typecheck sint",
            "  → evaluate 42 → {\"type\": \"sint\", \"value\": \"42\"} → PASS",
            "Error case: 1 + true → -32011 → expected {kind: error, type} → PASS",
            "Live test runs fact(5) → 120, if then → syntax, 1 + true → type,",
            "  and a deliberately wrong expectation → FAIL (reported, not hidden)",
            "Cases are deep-copied before Run: results tied to case id + source",
        ],
        weight="23%",
        size=20,
    )

    # --- 16 Integration ---
    content_slide(
        prs,
        "Integration, test evidence, tradeoffs, and limitations",
        [
            "End to end: register → sign in → reload → save → collection → Run",
            "Driven by the real auth.js + storage.js against live servers (Node)",
            "401 mid-edit → inline sign-in form; drafts kept, saved at revision 2",
            "DB stores source/expected; never executes LAMBDA (no code near secrets)",
            "41 automated tests OK in 14.8 s · nothing mocked on success paths",
        ],
        weight="15.5%",
    )

    # --- 17 Test map ---
    content_slide(
        prs,
        "Test evidence — brief items 1–11",
        [
            "1–5, 9  auth + hardening tests — passwords, sessions, CSRF, throttle",
            "  Logs scanned: no password, verifier, session token, or CSRF token",
            "6–8     library tests — 13 routes → 401; 9 cross-account routes → 404",
            "10      durability + real process-kill crash + backup/restore + migration",
            "11      integration + browser-module flow — real LAMBDA3, drafts kept",
            "Contract: responses validated against the OpenAPI schema",
            "Command: python -m unittest discover -s MySolution/tests -v",
        ],
        weight="15.5%",
        size=19,
    )

    # --- 18 Limitations ---
    content_slide(
        prs,
        "Limitations, next improvement, and close",
        [
            "Out of scope: email verify, password reset, MFA, account deletion",
            "Single process, single host; backups local; shared NAT = shared throttle",
            "Backups keep verifiers (restrict access) but no sessions or tokens",
            "Bonus: public HTTPS host, Secure cookie, HSTS, persistent DB + daily backup",
            "Next: atomic account self-deletion + backup retention policy",
            "Without CSRF / owner filter / transactions → forged deletes, data leaks, torn writes",
        ],
        weight="15.5%",
        size=20,
    )

    prs.save(OUT)
    print(f"wrote {OUT}")


if __name__ == "__main__":
    build()
