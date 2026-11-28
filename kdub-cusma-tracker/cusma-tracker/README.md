# Particulars

**K-Dub Hacks 2026 · Track 2 · Your Data, Working for You**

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

Select **Request missing evidence** to follow up on the rubber isolator pads
(`PC-ISOPAD-40A`). The request quotes the source invoice and names the missing
Attachment A-1. Copy the draft into your email client. When the supplier replies,
save the declaration text in the local workspace. The reviewer selects the country
and cites an exact passage before the decision updates the material record,
worksheet and dossier.

Open the origin dashboard and search for `HW-FST-KIT-M10`. Expand the material, choose
**Review evidence**, and follow the cited page to the supplier's origin statement.
Approving the Boltamer invoice in the synthetic fixture moves the transaction-value
floor from **87.51% to 92.25%** at the assumed 1.00 CAD per USD. The worksheet, graphs
and JSON dossier update with the decision. Use **Undo decision** to return the claim
to proposed.

The opening animation plays when you open or refresh the homepage. Following links
within the workspace goes directly to the content. **Skip intro** and Escape open the
dashboard immediately. With reduced motion enabled, the dashboard opens directly.
The bracket image is an illustration. The evidence viewer shows the stored source text.

### Public sample on GitHub Pages

The [public workspace](https://4onv.github.io/Particulars/) includes two interactive
cases. **Request missing evidence** opens Pacifica’s attachment request. **Load sample
reply** introduces a fictional supplier declaration for the reviewer to verify.
**Review sample invoice** opens Boltamer’s fastener origin statement. The dashboard
and downloads reflect both decisions in either order. Run the local workspace
to use your own declarations, review other claims and enter exchange rates.

The Pages workflow builds the combinations of both cases through the app’s review endpoints,
using a fresh database and the shipped fictional vault each time. To reproduce the
static site locally, run `python -m app.pages PATH_TO_EMPTY_DIRECTORY` and serve
that directory with `python -m http.server --directory PATH_TO_EMPTY_DIRECTORY`.

### Open an event workspace

On the [public site](https://4onv.github.io/Particulars/), drop a company ZIP anywhere
on the homepage or select **Choose ZIP**. The browser loads the analysis engine on demand, extracts
the files locally, matches the bill of materials to evidence and builds the selected
assembly’s dashboard. **Download a sample ZIP** gives you the Rivage example. For the
organizer dataset, select your own copy of Avonbrook.zip. Use **Optional import settings**
when your BOM uses custom headings or a supplier name differs from its vendor master
record. Each saved company and assembly appears under **On this device**.

ZIP analysis uses a Web Worker with a self-hosted Pyodide runtime, SQLite and
the same Python extraction and reconciliation code as the desktop tracker. The
worker reads CSV/TSV, XLSX, DOCX, emails, text and PDF text layers. Before choosing
a source ZIP, enable **Read scanned documents with OCR** to have the browser
recognize English, French and Spanish text on JPEGs, PNGs and PDF pages containing one
visible, uncropped JPEG scan. Cropped images, overlays and other PDF image formats
remain available for manual review. Each import attempts up to 64 candidate pages
within a five-minute recognition budget, starting with scanned PDFs. The report
identifies timeouts and pages that still need review.
The recognition engine and language data download on demand. Document processing
runs on the device. The dashboard reports scan coverage. Files that still
need a readable copy remain visible in the review queue.

You can also import a ZIP containing a prepared snapshot. From the tracker directory, with the
dependencies in `requirements.txt` installed, generate one from a reviewed database.

```sh
python -m app.workspace_pack --config PATH_TO_CONFIG --output Avonbrook-reviewed.zip
```

Starting with the original ZIP, pass the assembly code from the current master
BOM. Install `rapidocr-onnxruntime` for local OCR of scans and photographs.

```sh
python -m app.workspace_pack --archive Avonbrook.zip --product ASSEMBLY_CODE --name "Avonbrook" --output Avonbrook-reviewed.zip
```

Drop the generated ZIP onto the homepage. The browser opens the
dashboard and saves a local copy in IndexedDB. Select a company and assembly under
**On this device** to reopen it, or **Remove** to clear that copy. The
material records, cited document text, reviewed translations, country report,
assistant and dossier downloads travel together. The local FastAPI application
supports review decisions and new supplier replies. Generate a fresh pack to
bring those changes into the browser.

Public hosting distributes the reader and fictional examples. The provider ZIP,
database, event workspace pack and its records stay on the participant’s device,
in accordance with the [organizer’s data rules](https://kdubhacks.com/rules).

### Read the country breakdown

Each distinct component in the current bill of materials contributes once. **Reported
origins** can include a country that still needs an attributable document. **Documented
origins** requires eligible evidence matching the part. An invoice can name a part
and country on the same row. For steel, the reviewer can also follow an invoice’s
heat number to a matching mill certificate. Conflicting and unresolved materials
have their own rows. Expand any populated country to see its denominator, the
materials counted, citations and outstanding evidence. Monetary content appears
separately in the RVC worksheet.

### Review a flag’s decision history

Open a finding under **Review flags** to see its timestamped decisions. Public samples and ZIP imports keep this history in the browser. On a private FastAPI server, decisions use the server clock. To also record the connecting IP address, set `"record_review_ip": true` inside the `server` object in the private configuration and restart the reviewer. The setting defaults to off. Run `python -m app review-history --flag 4` against that workspace to inspect the private record. When a reverse proxy connects to the reviewer, the recorded address belongs to that proxy. IP addresses stay out of the web interface and dossier downloads.

### Read supplier evidence in English, French or Spanish

Choose **English**, **Français** or **Español** at the top of the workspace. Open an invoice
or a mill certificate to see its translation alongside the original. The
highlighted passage and dossier citations always use the original wording.
The missing-evidence workflow also copies the supplier request in the selected language.

The public fixture includes authored translations of its supplier documents and
buyer correspondence. The private app reads optional machine translations from
`tracker.readings.json` beside `tracker.db`. Treat this file as private vault data.
For reviewed material or product names, a private workspace can also keep
`tracker.labels.json` beside the database. Map the exact source wording to an object
such as `{"fr": "Plaque de montage", "es": "Placa de montaje"}`. The dashboard, material picker, worksheet
and material record use these display labels. Exports retain the source wording.
To generate English and French reading copies after importing new documents, install the optional translation tools
in a separate Python environment and run the generator from this directory:

```sh
python -m pip install ctranslate2==4.9.1 sentencepiece==0.2.3 lingua-language-detector==2.2.0
python -m app.translate_sources --models PATH_TO_MODELS --db PATH_TO_PRIVATE_TRACKER_DB
```

Download the [French–English](https://argos-net.com/v1/translate-fr_en-1_9.argosmodel)
and [English–French](https://argos-net.com/v1/translate-en_fr-1_9.argosmodel) Argos
packages. Extract both as ZIP archives into `PATH_TO_MODELS`, keeping their
`translate-fr_en-1_9` and `translate-en_fr-1_9` directories. These OPUS-MT
models are credited to Jörg Tiedemann and Santhosh Thottingal (2020) and distributed
under CC BY 4.0. Translation runs locally on the CPU.

Machine readings can contain language-detection, transcription or translation
errors. Compare disputed statements with the original. Tables, contact lines and
addresses stay as recorded. Quarantined documents and pages without extractable
text have no reading copy. Each reading matches the exact source text, so changed
pages use their originals until the next run. The server and Pages build do not
require translation packages or models.

## Quick start

### Bring another company’s files

Give each company its own folder containing a `config.json`, database and source
folder. Relative paths resolve from that configuration file. The importer walks
the source folder recursively. For example, the shipped Rivage configuration uses
this local field name for the material identifier.

```json
{
  "workspace_name": "Rivage Cycle Works",
  "product_line": "RC-P18",
  "vault_paths": ["vault"],
  "db_path": "tracker.db",
  "bom_columns": {"component_item": "Repère atelier"}
}
```

From the tracker directory, try the second workspace with its bundled fictional files.

```sh
python -m app --config ../fixtures/rivage/config.json pipeline
python -m app --config ../fixtures/rivage/config.json serve
```

Open **Documents → Column mapping** for a bill of materials to inspect its source
headings and recognized rows. Supported English, French and Spanish headers map to assembly,
component and quantity, plus fields such as currency and unit cost. If two columns
could represent the same field, inspect the finding, put the intended heading in
`bom_columns`, and rerun `pipeline`. Supplier statements retain a document, page
and quotation. A supplier address or BOM entry alone cannot verify origin.

An optional pricing CSV can specify `product_line,selling_price_cad,net_cost_cad`
for each assembly. The worksheet uses the selected product’s row. A workspace
can add its own `rules.json` when it has product-specific rules to review.

The in-browser evidence assistant classifies English, French and Spanish questions about a
selected material and answers from its imported records. New document types or
unrecognized table structures may need a mapping or an adapter. The public site
contains two static demonstration workspaces. Each company's own import runs locally.
To publish another **fictional** example, put its configuration and `vault/` under
`fixtures/<key>/` and add its key and display name to `fixtures/public-workspaces.json`.
The Pages build makes a separate database and URL for each listed example. A company
running a private import does not need a registry entry.

### Run the Bramhaven example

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
   `(document, page, verbatim quote)`. The optional model extractor checks the
   passage and its quoted value against the original page. A reviewer interprets
   the evidence and decides whether to approve the claim.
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

- `mock_vault_FAKE_DATA/` (one level up) is Bramhaven’s fictional vault with 14
  planted issues. The pytest suite checks recovery against the answer key.
- `fixtures/rivage/` (one level up) contains a separately configured fictional
  company, five source files and bilingual reading copies. Each public workspace
  builds from its own database.
- **Private provider workspace.** Extract the archive outside the repository. Keep a
  private `config.json`, `rules.json`, and database together there. Set `vault_paths`
  to the extracted folder and `product_line` to the assembly code in the current
  master BOM. Run `python -m app --config PATH_TO_PRIVATE_CONFIG pipeline` and then
  `python -m app --config PATH_TO_PRIVATE_CONFIG serve`. CLI exports are saved beside
  the selected database. For scanned pages and photos, install
  `rapidocr-onnxruntime` in the local virtual environment before indexing. OCR runs
  locally and its transcriptions are labeled in the source viewer.

## Models / services used

- **Extraction:** `MockLLM` — a deterministic offline extractor (structured-CSV handlers +
  regex battery with verbatim-quote citation). Zero keys, zero network, reproducible.
- **Optional real LLM:** any OpenAI-compatible endpoint — set `llm.provider` to
  `openai-compat`, add `base_url`, `model`, and `api_key_env` in `config.json` (e.g. a
  DeepSeek key). This option sends document text to the configured endpoint.
  The extractor discards proposals whose quotations cannot be located on a source page.
  An origin proposal also needs an explicit, matching origin statement. The tracker caches the provider's response for an
  identical document prompt, endpoint, model and temperature. Reusing it checks
  the citations against the source again and saves an API call.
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
- The CLI's `--fresh` and `reset` options save a timestamped SQLite backup beside the
  selected database before clearing it. The CLI prints the backup path.

## What we'd build next

1. **Digital Product Passport view** over the same evidence store (identity, materials,
   origin, certificates, repair data — every field links to its source) served behind a
   QR code, EU-buyer facing.
2. **MCP server** so a buyer's AI agent can ask "show me the origin dossier for BRK-2200"
   with evidence-cited answers and audience-aware disclosure (costs masked for buyers).
3. **Freshness agents** — watch-folder ingestion of new invoices/certificates with
   drift alerts (certificates aging out, origin claims changing).
4. **Multilingual supplier requests** — extend the attachment request to the Québec
   mill with a French draft linked to the missing certificate.
5. **Verifiable-credentials signing** for dossier exports so buyers can validate
   provenance cryptographically.
