# Presentation materials — Assign10

Recording follows **Assign06-style rules** (confirmed with instructor): face
visible (webcam inset), slides readable, audible narration, and a playable
file or accessible link documented in `README.md`. Length is not a fixed
15–20 minutes — **cover every rubric topic he asked for**.

| File | Role |
| --- | --- |
| `final-slides.pptx` | Slide deck (rubric-aligned titles; **no speaker notes**) |
| `final-slides.pdf` | PDF export of the deck (when present) |
| **`presentation-script.docx`** | **Spoken script (Word) — use this while recording** |
| **`presentation-script.pdf`** | **Same script as PDF** |
| `tools/build_slides.py` | Rebuild the deck |
| `tools/build_script_doc.py` | Rebuild the Word script |

Script is **not** in PowerPoint notes. Open the Word/PDF script beside the deck.

## Rubric coverage (explanation 70%)

Hit every line; weights guide emphasis, not a hard clock:

| Rubric line | Weight | Slides | Emphasis |
| --- | ---: | --- | --- |
| Architecture, component boundaries, and design choices | 8.5% | 3–4 | Boundaries + one request trace |
| Authentication, session security, CSRF, and ownership | 12.5% | 5–7 | Passwords, sessions, CSRF, 404 ownership |
| REST API, database design, durability, and recovery | 10.5% | 8–9 | ETags, WAL, real crash test, scrubbed backups |
| **LAMBDA3 walkthrough + source-to-result trace** | **23%** | **10–15** | **Biggest block — real traces from `tools/lambda3_trace.py`** |
| Integration, test evidence, tradeoffs, and limitations | 15.5% | 16–18 | 41 tests, representative ones explained, honest limits |

Suggested pacing ~18 minutes if you talk at a normal rate; go longer if needed
to finish LAMBDA3 and testing thoroughly. Do not skip the source-to-result
trace or the test evidence.

## Recording checklist (Assign06-style)

1. Face visible (webcam corner), slides full-screen and readable, mic clear.
2. Walk the rubric in order; use `presentation-script.docx` as the cue sheet.
3. No live UI demo — after slide 15 go straight to slide 16 and narrate the
   integration-test evidence. For LAMBDA3, the slides already show the real
   `tools/lambda3_trace.py` output.
4. Upload a playable file or put an **accessible** link in `README.md` (no
   permission request for the instructor).
5. After upload: verify length covers all topics, face, slides, audio, access.
