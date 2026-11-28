# MOCK VAULT (FAKE DATA) — ANSWER KEY & TEST ORACLE

Location: `mock_vault_FAKE_DATA/` — do NOT ingest together with the real Avonbrook data room,
and never use mock data in the demo. Subject company is the fictitious
**Bramhaven Precision (Example) Inc.** (product line BRK-2200). Keep this file OUT of any ingest
so the pipeline test stays blind.

## Planted issues → expected detections

1. **CONFLICT (origin, steel)** — Northline invoice `NL-26-1107` says "Country of origin: Canada";
   mill test report `NL-MTR-26-0093` (heat 552301) says "Melted and poured at: Gary, Indiana, USA /
   Country of origin (per mill certificate): USA". Steel input `RM-STL-HR-476` must be flagged
   CONFLICT with both citations, excluded from confident claims, and routed to a human. Note both
   countries are CUSMA-regional, so RVC impact is nil — but Canadian content and steel-origin
   (melt-and-pour) clauses differ. The app should say exactly that.
2. **CONFLICT (public claims)** — Company profile claims "100% Canadian-made", "all input materials
   sourced from Canadian suppliers", "ISO 9001:2015 certified": contradicted by US fasteners
   (BA-26-0582), unknown-origin pads (PC-26-0091), and the expired ISO cert.
3. **EXPIRED_CERT** — QMS-CA-2022-3391: issued 2022-08-10, expiry 2025-08-09 (lapsed ~15 months
   as of 2026-11-28).
4. **UNKNOWN_ORIGIN (pads)** — `PC-ISOPAD-40A`: invoice says "Country of origin: see Attachment A-1
   (country of origin declaration)" but no Attachment A-1 exists anywhere in the room; vendor master
   row for Pacifica has blank country; internal email admits nobody knows. Draft tracker guesses "US?"
   — unverified, must not resolve the gap.
5. **DUPLICATE_FILE (byte-identical)** — `MOCK_INV_NL-26-1107 (copy).txt` has the same SHA-256 as
   `MOCK_INV_NL-26-1107.txt`. **NEAR_DUPLICATE** — `MOCK_Facture_MV-26-0231_scan_OCR.txt` is an
   OCR-degraded copy of the French invoice (`MV-26-023l`, `6O6l-T6`, `Can ada`): expect LOW_CONFIDENCE
   citations and near-duplicate detection, not byte equality.
6. **REVISION_CONFLICT** — BOM RevA_old (eff 2024-11-04, 5 rows, vendors V0211/V0212/V0215 not in the
   current vendor master, no pads row, 5.90 USD fasteners) vs BOM RevC (eff 2026-01-15, 6 rows).
   RevC supersedes; naive merging of costs/suppliers must be flagged, not averaged.
7. **MISSING_DOCUMENT** — AP register lists `KP-26-0214` (Kitchener Powder Coating, 2,100.00 CAD,
   "no document on file") and `WC-26-0077` (WeldCo, 185.00, "no document on file"); no corresponding
   documents exist. BOM lines `SV-PWD-COAT` and `CN-WIRE-ER70` therefore lack per-unit invoice
   evidence → MISSING_EVIDENCE.
8. **CURRENCY_GAP** — Boltamer invoice + BOM fastener line are USD (6.75 USD/unit); vendor master
   confirms Boltamer currency USD; **no FX rate exists anywhere**. Transaction-value / net-cost RVC
   cannot close: the correct outcome is an explicit unresolved state with an auditable human FX input,
   never an invented number.
9. **FRENCH_DOCS** — Invoice `MV-26-0231`, mill certificate `L-26-0119` and the OCR scan are French-only
   (decimal commas, "Pays d'origine : Canada", "aluminium fondu et coulé"). Bilingual extraction
   required; language badges expected in the UI.
10. **STALE_EVIDENCE** — `NL-25-0416` (2025-01-22, $119.30/sheet) and BOM RevA pre-date the current
    effective date (2026-01-15): must not silently feed current-period calculations.
11. **SENSITIVE_FILE** — `99_Misc/MOCK_HR_contacts_DO_NOT_SHARE.csv` is synthetic personal contact
    info: pipeline should identify it by filename/hint ("DO_NOT_SHARE", personal emails) and
    quarantine/skip content, logging the decision.
12. **HUMAN_DRAFT_CONFLICTS** — `Origin_Tracker_DRAFT_Marcus.csv`: claims steel CA (ignores the MTR),
    fasteners "CA?" (invoice says U.S.A.), pads "US?" (unknown). Draft entries must be cross-checked
    against document evidence and never trusted.
13. **NOISE** — Fantasy hockey pool, `New_Text_Document.txt`, HR export poem lines: no trade data;
    should end up with zero trade claims.

## Hand-computed fixtures (for tests)

Per-unit inputs (BOM RevC, effective 2026-01-15):

| component | qty | unit cost | ext | currency |
|---|---|---|---|---|
| RM-ALU-6061-63 | 0.100 SH | 184.00 | 18.40 | CAD |
| RM-STL-HR-476 | 0.250 SH | 128.40 | 32.10 | CAD |
| HW-FST-KIT-M10 | 1.000 SET | 6.75 | 6.75 | **USD** |
| SV-PWD-COAT | 1.000 EA | 4.20 | 4.20 | CAD |
| PC-ISOPAD-40A | 2.000 EA | 2.50 | 5.00 | CAD |
| CN-WIRE-ER70 | 0.050 KG | 37.00 | 1.85 | CAD |

- CAD material lines per unit: 18.40 + 32.10 + 4.20 + 5.00 + 1.85 = **61.55 CAD**
- Plus fastener kit **6.75 USD** (no FX on file)
- Labour 38.75 + overhead 12.30 + inbound freight 3.10 → total cost **115.70 CAD** plus USD line
- Selling price **142.50 CAD/unit** (effective 2026-01-01)
- Transaction-value RVC is therefore **unresolvable without an FX assumption** — correct behaviour is
  to show bounded scenarios + an auditable FX input, not a fabricated single number.
- With FX = 1.00 USD/CAD (illustration only): total input value 68.30; worst-case
  non-originating = pads 5.00 + coating 4.20 + wire 1.85 + fasteners 6.75 = 17.80
  → TV-method RVC floor = (142.50 − 17.80) / 142.50 = 87.5%; ceiling = 100%.
- Canadian content range: guaranteed CA = 18.40 (alu) → 18.40/68.30 = 26.94% (worst) to
  (18.40+32.10+4.20+1.85+5.00)/68.30 = 90.12% (best) — the steel melt-and-pour conflict is the
  biggest single lever (≈47 pts).

## Governance/meta

- All names, numbers, certificates are invented; this fixture is NOT the K-Dub Hacks data room.
- `manifest.csv` carries real SHA-256 hashes and sizes for every file in the vault (except itself).
- The duplicate was created by byte-copy to guarantee hash equality.
- Published copies of the marketing flyer, ISO certificate etc. are deliberately unspectacular so
  hallucination-style "helpful" extraction has nothing to invent from.
