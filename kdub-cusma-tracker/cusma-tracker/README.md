# CUSMA Content Tracker

**K-Dub Hacks 2026 — Track A: Your Data, Working for You**

An evidence-first CUSMA content tracker for a small Canadian manufacturer. It ingests a
messy document vault (invoices, BOMs, mill certificates, French-only supplier documents,
scans, emails, AP registers), traces each input of a product line back to its supplier and
country of origin, estimates regional value content (RVC) and Canadian content, suggests
HS codes for a person to confirm, and flags missing, conflicting, expired or doubtful
evidence.

> **This is evidence tooling, not legal software.** It never declares "this qualifies
> under CUSMA." It shows the evidence, the math, and the gaps. A person makes every
> determination. The vocabulary is *supports / does not support under a scenario*, never
> "qualified."

## Project status & testing state (as of 2026-11-28, initial build)

- Core pipeline verified end-to-end on the shipped mock vault: 26 files ingested,
  1 byte-duplicate detected, 1 sensitive file quarantined, 272 cited claims extracted
  (English + French), all 14 planted issues discovered cold, RVC fixture math matches
  hand calculations.
- Test suite: **16/16 passing** (`python -m pytest -q`) on a self-contained synthetic
  fixture, including the review-reward loop (approving a supplier's origin invoice raises
  the RVC floor from 87.51% to 92.25% on the fixture).
- Review UI verified locally: every route renders, and the FX-decision POST records a
  human-decision rate in the audit log and recomputes the scenario bounds.

### Known open issues (from the initial code review — honest list)

1. **No authentication or CSRF protection on the review UI.** Fine for a single-user
   local run (binds 127.0.0.1 by default), but it must not be published to the internet
   as-is — the event's published-demo requirement needs demo logins + origin checks
   first. Unauthenticated POST endpoints include `/claim/{id}/approve`, `/worksheet/fx`,
   and `/pipeline/rebuild` (which re-derives flags).
2. **Open redirect** via the unvalidated `Referer` header on POST actions.
3. **`ingest` is not idempotent:** re-running it on the same vault inserts a duplicate
   row per file; a duplicate canonical row for the same document can inflate
   corroboration (`docs_distinct`) and shift RVC bounds. Expect `--fresh`-style
   throwaway databases during development, not incremental re-ingests.
4. **`--fresh` / `reset` delete the entire database silently** — including every human
   approval, FX decision, and flag acknowledgement.
5. **Rebuilds can silently re-open acknowledged flags** when flag messages embed
   changing values (e.g. "(476 days ago)") — acknowledged/resolved state is carried over
   by exact message match.
6. **Stale-flagged evidence still counts toward corroboration:** an invoice predating
   the current BOM period can pair with a current document to make single-source origin
   look corroborated in the floor scenario.
7. **Two country-validity definitions** (`llm.py` alias map vs `reconcile.py`
   `TWO_LETTER_CODES`) can produce contradictory handling for two-letter codes printed
   on documents (e.g. "Country of origin: CA").
8. **Dossier `open_flags` predicate** (`status != 'resolved'`) disagrees with UI/calc
   (`status = 'open'`), so acknowledged flags appear as open in exports.
9. **GET `/export` writes files to server disk** (minute-resolution names can overwrite)
   and duplicate audit rows on double-submitted approvals.
10. **Fixture drift risk:** the test fixture, the shipped mock vault, and the answer key
    are three hand-synced authorities; the automated cross-check covers only 5 of 14
    planted flag kinds and no fixture numbers.

Minor dead code (unused imports, an unused `llm_cache` table, `max_retries` plumbing,
several unused parameters/locals/template contexts) is catalogued in the review and
left for a cleanup pass.

### Real event data — licensing warning

The real K-Dub Hacks dataset (the Avonbrook data room) is provided for this event only
and **must never be committed to this or any public repository**. This repo ships only
`mock_vault_FAKE_DATA/` — a synthetic, clearly-labeled fictitious fixture — plus its
answer key. If you point the app at the real data room locally, keep it out of git.

## Quick start

```bash
cd cusma-tracker
python -m venv .venv
.venv\Scripts\activate            # Windows
pip install -r requirements.txt

python -m app demo                # full pipeline on the mock vault + printed summary
python -m app serve               # review UI at http://127.0.0.1:8000
python -m pytest -q               # 16 end-to-end tests
```

**Core pipeline needs only the Python standard library** (sqlite3, csv, re, email,
difflib, hashlib). Optional packages (FastAPI UI, pdfplumber/openpyxl/python-docx for the
real data room's PDF/XLSX/DOCX files) degrade gracefully: a missing dependency never
breaks the run — the document is recorded as "skipped: dependency missing".

## The trust model (the whole app in three lines)

1. **AI proposes.** Every extracted value is a *claim* with a chain of custody:
   `(document, page, verbatim quote)`. Quotes that cannot be located in the source text
   are stored at low confidence with the mismatch noted — never silently trusted.
2. **Code calculates.** All RVC / Canadian-content arithmetic is deterministic Python
   over the evidence. No LLM ever does math. Uncertainty is resolved by showing bounded
   scenarios (floor / after-approvals / ceiling), never by inventing a number. Missing FX
   rates stay visibly unresolved.
3. **A person decides.** Claims and HS suggestions are `proposed → approved/rejected`
   with an audit log entry (who, when, before/after). Only reviewed evidence hardens the
   worksheet — approving a supplier's origin invoice visibly *raises the RVC floor*.

## Architecture

```mermaid
flowchart LR
    V[Vault: local folders<br/>PDFs, CSVs, EML, scans, FR docs] --> ING[ingest.py<br/>SHA-256 hash, byte-duplicate<br/>detection, sensitive-file quarantine]
    ING --> DB[(SQLite evidence store<br/>docs · claims · inputs · flags<br/>hs_suggestions · audit_log)]
    EXT[llm.py + extract.py<br/>MockLLM offline or OpenAI-compatible<br/>structured-CSV + quoted-regex claims] --> DB
    DB --> REC[reconcile.py<br/>suppliers, BOM revisions, evidence<br/>attachment, origin status, 14 flag types]
    REC --> CAL[calc.py<br/>deterministic RVC TV/NC,<br/>Canadian content, sensitivity]
    CAL --> RK[(rvc_runs snapshots)]
    DB --> UI[server.py — FastAPI review UI<br/>approve/reject, FX decision,<br/>flag board, citation viewer]
    RK --> UI
    DB --> EXP[export.py<br/>evidence dossier JSON/CSV]
```

Review UI pages: overview + buyer demands, input detail (evidence chain with clickable
citations into the source text), RVC worksheet (scenario bounds, FX recording, per-input
contributions, close-these-gaps-first), flag board (acknowledge/resolve, states survive
rebuilds), document browser, and dossier export.

## Flag taxonomy (what the app catches)

| Flag | Meaning |
|---|---|
| `CONFLICT_ORIGIN` | documents state different countries for the same input (e.g. invoice "Canada" vs mill test report "melted and poured USA") |
| `UNKNOWN_ORIGIN` | no country evidence; high severity when the invoice defers to a missing attachment or staff admit it's unknown |
| `EXPIRED_CERT` | certificate validity window lapsed (validity windows are first-class) |
| `DUPLICATE_FILE` | byte-identical file (same SHA-256) — canonical kept, copy excluded |
| `NEAR_DUPLICATE` | OCR-degraded scan of another document (fuzzy invoice-number match + supplier link) |
| `MISSING_DOCUMENT` | AP register references an invoice that isn't in the vault; invoice defers origin to an attachment that doesn't exist |
| `REVISION_CONFLICT` | superseded BOM revision(s) exist — cost/supplier diffs listed, only current revision feeds calculations |
| `CURRENCY_GAP` | USD-priced input with no FX rate on file anywhere — RVC cannot close without an auditable rate |
| `DRAFT_CONFLICT` / `DRAFT_UNVERIFIED` | human draft tracker disagrees with (or substitutes for) document evidence — drafts never count as evidence |
| `PUBLIC_CLAIM_CONFLICT` | marketing claims ("100% Canadian-made", "ISO certified") contradicted by documents |
| `STALE_EVIDENCE` | document predates the current BOM effective period — kept as history |
| `SENSITIVE_FILE` | filename indicates personal data — content **never read**, quarantined at ingest |
| `NO_TRADE_CONTENT` | noise files excluded from trade evidence |

## Data

- `mock_vault_FAKE_DATA/` (one level up) is a **fictitious** test fixture vault with 14
  planted issues (see `MOCK_VAULT_FAKE_DATA_ANSWER_KEY.md`): the app must discover them
  cold, and the pytest suite verifies it does. Never mix mock data into real analysis and
  never demo with mock data.
- **Real data room:** point `config.json` → `vault_paths` at the Avonbrook folder and pick
  the product line. The reader layer handles native PDFs, scanned PDFs/photos (with
  Tesseract installed), XLSX, DOCX, EML, CSV and TXT, in English and French.

## Models / services used

- **Extraction:** `MockLLM` — a deterministic offline extractor (structured-CSV handlers +
  regex battery with verbatim-quote citation). Zero keys, zero network, reproducible.
- **Optional real LLM:** any OpenAI-compatible endpoint — set `llm.provider` to
  `openai-compat`, add `base_url`, `model`, and `api_key_env` in `config.json` (e.g. a
  DeepSeek key). Model output must quote the document verbatim; unlocatable quotes are
  demoted to low confidence.
- **Everything else:** Python standard library + FastAPI/Jinja2 for the UI.

## Tests

`tests/test_pipeline.py` builds a synthetic vault in `tmp_path` and asserts the
behaviours that matter: duplicate detection, conflict evidence chains, quarantine, all
planted flags, bounded RVC math against hand-computed fixtures (floor 87.51 / mid 92.25 /
ceiling 100.0 on TV method), the FX gap, sensitivity ranking, and the review-reward loop
(approving the Boltamer invoice origin raises the floor from 87.51 to 92.25).

```bash
python -m pytest -q
```

## Limitations (honest ones)

- Identification is config/heuristic-driven, tuned to the data-room shapes; exotic
  document layouts may need a new MockLLM strategy or the real LLM provider.
- RVC thresholds and HS seeds in `rules.json` are **illustrative scaffolding** for
  organizing evidence — a person must confirm current rule text and classification.
- The AP-register join assumes one input per supplier where multiple inputs share a
  vendor (flagged as `pending_check` in those cases).
- No authentication on the UI yet — run it locally; demo credentials can be layered with
  a middleware later.

## What we'd build next

1. **Digital Product Passport view** over the same evidence store (identity, materials,
   origin, certificates, repair data — every field links to its source) served behind a
   QR code, EU-buyer facing.
2. **MCP server** so a buyer's AI agent can ask "show me the origin dossier for BRK-2200"
   with evidence-cited answers and audience-aware disclosure (costs masked for buyers).
3. **Freshness agents** — watch-folder ingestion of new invoices/certificates with
   drift alerts (certificates aging out, origin claims changing).
4. **Supplier RFI drafting** — turn each `MISSING_DOCUMENT` flag into a ready-to-send
   email in the supplier's language (French for the Québec mill).
5. **Verifiable-credentials signing** for dossier exports so buyers can validate
   provenance cryptographically.
