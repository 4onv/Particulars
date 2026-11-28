# Particulars

**K-Dub Hacks 2026 · Track A · Your Data, Working for You**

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

## Review a material

Open the origin dashboard and search for `HW-FST-KIT-M10`. Expand the material, choose
**Review evidence**, and follow the cited page to the supplier's origin statement.
Approving the Boltamer invoice in the synthetic fixture moves the transaction-value
floor from **87.51% to 92.25%** at the assumed 1.00 CAD per USD. The worksheet, graphs
and JSON dossier update with the decision. Use **Undo decision** to return the claim
to proposed.

The opening animation plays when you open or refresh the homepage on desktop. Following links
within the workspace goes directly to the content. **Skip intro** and Escape open the
dashboard immediately. With reduced motion enabled, the dashboard opens directly.
The bracket image is an illustration. The evidence viewer shows the stored source text.

### Public sample on GitHub Pages

The [public workspace](https://4onv.github.io/Particulars/) uses the fictional
Bramhaven vault. **Investigate conflicting steel origin** opens the invoice and
mill report side by side. **Try a review** opens the fastener claim with approval
and supplier confirmation options. The browser keeps the review reason and
includes it in the downloaded JSON dossier.

The Pages workflow generates the baseline and supplier-confirmation previews from
the same pending claims. It generates the approved preview through the FastAPI
claim review endpoint. To build the installable sample, run
`python -m app.pages PATH_TO_EMPTY_DIRECTORY` and serve the result over HTTPS.
On localhost, HTTP also supports service workers. Android and iPhone installation
steps are in the [project README](../../README.md#install-the-web-app-on-android-or-iphone).

### Private Avonbrook run

Keep the organizer-supplied Avonbrook vault outside the repository in company-controlled
storage. In a private directory, copy `config.json` and `rules.json` from the tracker.
Set `vault_paths` to the absolute path of the official vault, `db_path` to a fresh
SQLite file in that private directory, and `product_line` to the parent item code
in the official BOM. Keep the extraction provider set to `mock` for offline
extraction.

```sh
python -m app --config PATH_TO_PRIVATE_CONFIG pipeline
python -m app --config PATH_TO_PRIVATE_CONFIG serve
```

For the official demo recording, start with the pipeline processing the Avonbrook
vault. Open one French supplier record under **Documents**, follow its cited passage
to the matching material input, then show the worksheet and dossier. The public
Pages build always uses the shipped Bramhaven fixture.

## Quick start

```bash
cd kdub-cusma-tracker/cusma-tracker
python -m venv .venv
.venv\Scripts\activate            # Windows, or source .venv/bin/activate on macOS/Linux
pip install -r requirements.txt

python -m app demo                # full pipeline on the mock vault + printed summary
python -m app serve               # review UI at http://127.0.0.1:8000
python -m pytest -q               # pipeline and web review tests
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
  cold, and the pytest suite verifies it does. Use this fixture for public exploration.
- **Real data room:** point the private configuration’s `vault_paths` at the Avonbrook folder and pick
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

`tests/test_review_ui.py` exercises the full review-to-download workflow, document routing,
missing costing, FX validation, stable review IDs and consistent dossier output.

```bash
python -m pytest -q
```

## Limitations

- Identification is config/heuristic-driven, tuned to the data-room shapes; exotic
  document layouts may need a new MockLLM strategy or the real LLM provider.
- RVC thresholds and HS seeds in `rules.json` are **illustrative scaffolding** for
  organizing evidence — a person must confirm current rule text and classification.
- The AP-register join assumes one input per supplier where multiple inputs share a
  vendor (flagged as `pending_check` in those cases).
- The UI is designed for a local, single-reviewer session. Shared hosting with real
  documents requires authenticated reviewers, access controls and cross-site request protection.
- Each database tracks one configured product line. The costing layout is tailored to
  the bracket fixture. Test source matching and costing against a private event vault
  before using its results.
- The CLI's `--fresh` and `reset` options delete the selected database, including review
  decisions. Use a separate database for disposable runs.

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
