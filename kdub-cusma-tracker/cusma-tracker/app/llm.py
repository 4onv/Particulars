"""LLM clients.

MockLLM  - deterministic offline extractor (regex + structured-CSV strategies).
           Default provider: zero keys, zero network, reproducible results.
           It only records what is literally on the page; unknowns become
           claims about the *absence* of evidence, never guesses.

OpenAICompatibleClient - talks to any OpenAI-compatible /chat/completions
           endpoint (OpenAI, DeepSeek, local servers) using urllib. Model
           output must quote the document verbatim; quotes that cannot be
           located in the source text are stored as low-confidence with the
           mismatch noted - never silently trusted.
"""
from __future__ import annotations

import difflib
import hashlib
import io
import csv
import json
import re
import urllib.request
import urllib.error

from .countries import country_from_location, normalize_country, strip_accents
from .db import now
from .readers import OCR_MARKER


# ---------------------------------------------------------------- normalizers

def normalize_name(name: str) -> str:
    s = strip_accents(name or "").lower()
    s = re.sub(r"\((?:example|exemple)\)", " ", s)
    s = re.sub(r"\b(inc|ltd|llc|gmbh|corp|co|sa|cv|srl|distribution|limited)\b\.?", " ", s)
    s = re.sub(r"[^a-z0-9 ]", " ", s)
    s = re.sub(r"\s+", " ", s).strip()
    return s


def name_similarity(a: str, b: str) -> float:
    na, nb = normalize_name(a), normalize_name(b)
    if not na or not nb:
        return 0.0
    if na == nb:
        return 1.0
    if na.startswith(nb) or nb.startswith(na):
        return 0.92  # letterhead with trailing address/qualifiers
    return difflib.SequenceMatcher(None, na, nb).ratio()


def token_overlap(a: str, b: str) -> float:
    ta = {t for t in re.sub(r"[^a-z0-9 ]", " ", strip_accents(a.lower()).replace("mm", " mm ")).split() if len(t) > 1}
    tb = {t for t in re.sub(r"[^a-z0-9 ]", " ", strip_accents(b.lower()).replace("mm", " mm ")).split() if len(t) > 1}
    if not ta or not tb:
        return 0.0
    return len(ta & tb) / len(ta | tb)


# ---------------------------------------------------------------- CSV helpers

def _csv_rows(text: str):
    """Strip comment/blank footer lines, return (header_list, list_of_rows,
    list_of_original_line_strings)."""
    lines = [ln for ln in text.splitlines() if ln.strip() and not ln.lstrip().startswith("#")]
    if not lines:
        return [], [], []
    rows = list(csv.reader(io.StringIO("\n".join(lines))))
    header = [h.strip().lower() for h in rows[0]]
    data = rows[1:]
    quote_lines = lines[1:]
    return header, data, quote_lines


def _claim(doc_id, page, quote, subject_type, subject_ref, predicate, value,
           value_type="text", language="en", confidence="medium", note=""):
    return {
        "doc_id": doc_id, "page": page, "quote": quote,
        "subject_type": subject_type, "subject_ref": subject_ref,
        "predicate": predicate, "value": value, "value_type": value_type,
        "language": language, "confidence": confidence, "note": note,
    }


# ---------------------------------------------------------------- MockLLM

RE_ORIGIN = re.compile(
    r"(?:country\s+of\s+origin|pays\s+d.{1,2}rigine)\s*(?:\([^)]*\))?\s*[::]\s*([^\n]+)", re.I)
RE_ORIGIN_FR_WORD = re.compile(r"^\s*origine\s*[::]\s*([^\n]+)", re.I | re.M)
RE_ATTACHMENT = re.compile(r"see\s+attachment\s+([A-Z][-0-9A-Z]*)", re.I)
RE_ATTACHMENT_ANY = re.compile(r"attachment\s+([A-Z][-0-9A-Z]*)", re.I)
RE_MELT_POUR = re.compile(
    r"(?:melted\s+and\s+poured\s+at|aluminium\s+fondu\s+et\s+coul[ée]\s+à)\s*[::]?\s*([^\n]+)", re.I)
RE_INVOICE_NO = re.compile(
    r"(?:invoice\s*(?:no\.?|number|#)|facture\s*n[o0º°]?)\s*[::]?\s*([A-Za-z]{2,}-[A-Za-z0-9-]{2,})", re.I)
RE_DATE = re.compile(r"\bdate(?:\s+d['’][a-zéè]+)?\s*[::]\s*(20\d{2}-\d{2}-\d{2})", re.I)
RE_EXPIRY = re.compile(r"\b(?:expir(?:y|ation)(?:\s+date)?|échéance)\s*[::]?\s*(20\d{2}-\d{2}-\d{2})", re.I)
RE_ISSUE = re.compile(r"\b(?:issue\s+date|issued)\s*[::]\s*(20\d{2}-\d{2}-\d{2})", re.I)
RE_CERT_NO = re.compile(r"\bcertif(?:icate|cat)?\s*(?:no\.?|n[o0º°]?|#)?\s*[::]\s*([A-Za-z]{2}[-A-Za-z0-9]{4,})", re.I)
RE_REPORT_NO = re.compile(r"\breport\s*(?:no\.?|#)?\s*[::]\s*([A-Za-z0-9][A-Za-z0-9-]{3,})", re.I)
RE_TOTAL_EN = re.compile(r"\btotal\s*[::]?\s*\$?\s*([\d,]+\.\d{2})", re.I)
RE_CURRENCY = re.compile(r"\b(?:currency|devise)\s*[::]\s*([A-Z]{3})", re.I)
RE_PO_REF = re.compile(r"\b(PO-[A-Z0-9][A-Z0-9-]{3,})")
RE_COMPANY_LINE = re.compile(
    r"^.{0,80}?\b(?:inc\.?|ltd\.?|llc|gmbh|s\.a\.|corp\.?| incorporated| limited)\b.*$",
    re.I | re.M)
RE_MARKETING_CAN = re.compile(r"100%\s*canadian[- ]made|100%[ -]canadian", re.I)
RE_MARKETING_ISO = re.compile(r"iso\s*9001:2015\s*certified", re.I)
RE_MARKETING_DOMESTIC = re.compile(
    r"all\s+input\s+materials\s+sourced\s+from\s+canadian\s+suppliers", re.I)
RE_UNCERTAIN = re.compile(
    r"([^\n]*(?:not sure|don'?t know|couldn'?t locate|no paperwork|nobody can find)[^\n]*)", re.I)
RE_BOM_REF = re.compile(r"\(?BOM line ([A-Z0-9][A-Z0-9-]+)\)?")
RE_DEMAND_ORIGIN = re.compile(r"certification of origin", re.I)
RE_DEMAND_CUSMA = re.compile(r"\busmca\b|\bcusma\b", re.I)
RE_DEMAND_DPP = re.compile(r"digital product passport", re.I)
RE_HEAT_NO = re.compile(r"\bheat\s*(?:no\.?|#)?\s*[::]?\s*([A-Z0-9][A-Z0-9-]{2,})", re.I)


class MockLLM:
    """Deterministic offline extractor. Regex + structured-CSV strategies.
    Produces schema-identical claims to a real model, with exact quotes."""

    name = "mock"

    def extract(self, doc: dict, pages: list[str]) -> list[dict]:
        meta = json.loads(doc["meta_json"] or "{}") if isinstance(doc.get("meta_json"), str) else {}
        hints = meta.get("hints", {}) or {}
        degraded = bool(hints.get("ocr") or hints.get("scan"))
        base_conf = "low" if degraded else "medium"
        text = "\n\n".join(pages)
        claims: list[dict] = []
        if doc["kind"] == "csv" and not degraded:
            claims.extend(self._structured_csv(doc, text, hints))
        if doc["kind"] == "xlsx" and not degraded:
            claims.extend(self._workbook(doc["id"], pages))
        claims.extend(self._freetext(doc, pages, base_conf, hints))
        return claims

    def _workbook(self, doc_id, pages):
        """Read product-specific BOM and costing tables while retaining each source row."""
        assemblies, sheets, claims = {}, [], []
        for page, text in enumerate(pages, 1):
            title, _, body = text.partition("\n")
            if not title.startswith("### Sheet: "):
                continue
            lines = body.splitlines(keepends=True)
            reader = csv.reader(lines)
            rows, last = [], 0
            for cells in reader:
                quote = "".join(lines[last:reader.line_num]).rstrip("\r\n")
                rows.append(([c.strip() for c in cells], quote))
                last = reader.line_num
            for pos, (cells, _) in enumerate(rows):
                cols = [re.sub(r"[^a-z0-9]+", "_", c.lower()).strip("_") for c in cells]
                headings = set(cols)
                if not ({"part_no","input_p_n","invoice_no"} & headings):
                    continue
                records = [(dict(zip(cols, values)), q) for values, q in rows[pos+1:]]
                if {"part_no", "drawing_rev", "rev_date"} <= headings:
                    for row, _ in records:
                        rev = re.search(r"\brev(?:ision)?\.?\s*([A-Z0-9]+)\b", row.get("drawing_rev", ""), re.I)
                        eff = row.get("rev_date", "")[:10]
                        if rev and re.fullmatch(r"\d{4}-\d\d-\d\d", eff):
                            assemblies[row["part_no"].casefold()] = (row["part_no"], rev[1], eff)
                    break
                if {"part_no", "price_cad", "material_cad", "unit_cost_cad"} <= headings:
                    for row, q in records:
                        if row.get("part_no") and re.fullmatch(r"\d+(?:\.\d+)?", row.get("price_cad", "")):
                            claims.append(_claim(doc_id, page, q, "product_cost", row["part_no"],
                                                 "selling_price_cad", row["price_cad"], "number",
                                                 confidence="high", note="CAD selling price per unit"))
                    break
                if {"input_p_n", "line", "qty", "unit_cost_cad", "ext_cost_cad"} <= headings:
                    sheets.append((page, title.removeprefix("### Sheet: ").strip(), records))
                    break
                if {"invoice_no", "vendor", "cur", "total", "invoice_date"} <= headings:
                    for row, q in records:
                        if not row.get("invoice_no") or not row.get("vendor"):
                            continue
                        for col, pred in (("vendor","vendor_code"), ("invoice_date","date"),
                                          ("total","amount"), ("cur","currency"), ("status","status")):
                            if row.get(col):
                                claims.append(_claim(doc_id, page, q, "ap_entry", row["invoice_no"], pred,
                                                     row[col], confidence="high", note="AP register"))
                    break
        for page, sheet, rows in sheets:
            product = assemblies.get(sheet.casefold())
            if not product:
                continue
            parent, revision, effective = product
            for row, q in rows:
                component = row.get("input_p_n")
                if not component or not row.get("line", "").isdigit():
                    continue
                fields = {"parent_item": parent, "eff_date": effective, "component_desc": row.get("description"),
                          "qty_per": row.get("qty"), "uom": row.get("uom"), "std_cost": row.get("unit_cost_cad"),
                          "ext_std_cost": row.get("ext_cost_cad"), "cost_currency": "CAD",
                          "supplier_name": row.get("supplier"), "bom_origin_statement": row.get("origin"),
                          "hs_suggestion": row.get("hs_suggested")}
                for predicate, value in fields.items():
                    if value:
                        claims.append(_claim(doc_id, page, q, "bom_line", component, predicate, value,
                                             confidence="high", note=f"bom rev={revision}"))
        return claims

    # ---------------- structured CSV handlers ----------------
    def _structured_csv(self, doc, text, hints):
        header, rows, quotes = _csv_rows(text)
        if not header:
            return []
        hs = set(header)
        out: list[dict] = []

        if "product_line" in hs and hs & {"selling_price_cad", "net_cost_cad"}:
            for cells, quote in zip(rows, quotes):
                record = dict(zip(header, cells))
                product = record.get("product_line", "").strip()
                for field in ("selling_price_cad", "net_cost_cad"):
                    amount = record.get(field, "").strip()
                    if product and re.fullmatch(r"\d+(?:\.\d+)?", amount):
                        out.append(_claim(doc["id"], 1, quote, "product_cost", product, field,
                                          amount, "number", confidence="high", note="CAD per unit"))
            return out

        if {"vendor_code", "vendor_name"} <= hs and "invoice_no" not in hs:
            for row, q in zip(rows, quotes):
                rec = dict(zip(header, row))
                vid = (rec.get("vendor_id") or rec.get("vendor_code") or "").strip().upper()
                if not vid:
                    continue
                nm = rec.get("vendor_name") or ""
                out.append(_claim(doc["id"], 1, q, "supplier", vid, "name", nm,
                                  confidence="high", note="vendor master"))
                alias = (rec.get("vendor_code") or "").strip().upper()
                if alias and alias != vid:
                    out.append(_claim(doc["id"], 1, q, "supplier", vid, "vendor_alias",
                                      alias, confidence="high"))
                if (rec.get("country") or "").strip():
                    out.append(_claim(doc["id"], 1, q, "supplier", vid, "country",
                                      (rec.get("country") or "").strip(), value_type="country",
                                      confidence="high"))
                if (rec.get("currency") or "").strip():
                    out.append(_claim(doc["id"], 1, q, "supplier", vid, "currency",
                                      (rec.get("currency") or "").strip(), confidence="high"))
            return out

        if {"parent_item", "component_item"} <= hs:
            for row, q in zip(rows, quotes):
                rec = dict(zip(header, row))
                comp = (rec.get("component_item") or "").strip()
                if not comp:
                    continue
                rev = (rec.get("parent_rev") or "").strip()
                def _c(pred, col, vtype="text"):
                    v = (rec.get(col) or "").strip()
                    if v:
                        out.append(_claim(doc["id"], 1, q, "bom_line", comp, pred, v,
                                          value_type=vtype, confidence="high",
                                          note=f"bom rev={rev}"))
                _c("parent_item", "parent_item")
                _c("component_desc", "component_desc")
                _c("qty_per", "qty_per", "number")
                _c("uom", "uom")
                _c("std_cost", "std_cost", "number")
                _c("ext_std_cost", "ext_std_cost", "number")
                _c("vendor_code", "vendor_code")
                _c("eff_date", "eff_date", "date")
                _c("material_source", "make_buy")
            return out

        if {"invoice_no", "vendor_code"} <= hs and "amount" in hs:
            for row, q in zip(rows, quotes):
                rec = dict(zip(header, row))
                inv = (rec.get("invoice_no") or "").strip()
                if not inv:
                    continue
                def _c(pred, col, vtype="text"):
                    v = (rec.get(col) or "").strip()
                    if v:
                        out.append(_claim(doc["id"], 1, q, "ap_entry", inv, pred, v,
                                          value_type=vtype, confidence="high",
                                          note="AP register"))
                _c("vendor_code", "vendor_code")
                _c("date", "date", "date")
                _c("amount", "amount", "number")
                _c("currency", "currency")
                _c("status", "status")
                _c("note", "notes")
            return out

        if {"component", "country_of_origin"} <= hs:
            for row, q in zip(rows, quotes):
                rec = dict(zip(header, row))
                comp = (rec.get("component") or "").strip()
                if not comp:
                    continue
                conf = (rec.get("confidence") or "medium").strip().lower() or "medium"
                val = (rec.get("country_of_origin") or "").strip()
                out.append(_claim(doc["id"], 1, q, "input", comp, "draft_origin_country",
                                  val, value_type="country", confidence=conf,
                                  note="human draft CSV - UNVERIFIED"))
            return out

        if {"item", "amount", "currency"} <= hs:
            for row, q in zip(rows, quotes):
                rec = dict(zip(header, row))
                item = (rec.get("item") or "").strip()
                if not item:
                    continue
                out.append(_claim(doc["id"], 1, q, "costsheet", item, "amount",
                                  (rec.get("amount") or "").strip(), value_type="number",
                                  confidence="high", note="costing sheet"))
                out.append(_claim(doc["id"], 1, q, "costsheet", item, "currency",
                                  (rec.get("currency") or "").strip(), confidence="high"))
                if (rec.get("notes") or "").strip():
                    out.append(_claim(doc["id"], 1, q, "costsheet", item, "note",
                                      rec["notes"].strip()))
            return out

        if {"cust_id", "cust_code"} <= hs:
            for row, q in zip(rows, quotes):
                rec = dict(zip(header, row))
                c = (rec.get("cust_code") or "").strip()
                if c:
                    out.append(_claim(doc["id"], 1, q, "customer", c, "name",
                                      rec.get("name") or "", confidence="high"))
                    if (rec.get("country") or "").strip():
                        out.append(_claim(doc["id"], 1, q, "customer", c, "country",
                                          rec["country"].strip(), value_type="country",
                                          confidence="high"))
            return out

        if "personal_email" in hs or "sin" in hs:
            return []  # safety net: never extract from PII-shaped tables
        return out

    # ---------------- free-text regex battery ----------------
    def _freetext(self, doc, pages, base_conf, hints):
        out: list[dict] = []
        did = doc["id"]
        seen_predicates: set[str] = set()

        def add(claim):
            key = (claim["subject_type"], claim["subject_ref"], claim["predicate"], claim["value"])
            if key in seen_predicates:
                return
            seen_predicates.add(key)
            out.append(claim)

        for page_no, page in enumerate(pages, start=1):
            lang = "fr" if any(m in page.lower() for m in ("d'origine", "facture", "pays d")) else "en"
            conf = "low" if page.startswith(OCR_MARKER) else base_conf

            for m in RE_ORIGIN.finditer(page):
                raw = m.group(1).strip()
                att = RE_ATTACHMENT.search(raw)
                line = page[max(0, m.start() - 40):m.end()].splitlines()[-1]
                if att:
                    add(_claim(did, page_no, line.strip(), "doc", str(did),
                               "origin_attachment_ref", att.group(1), confidence=conf,
                               note="invoice defers origin to a referenced attachment",
                               language=lang))
                    add(_claim(did, page_no, line.strip(), "doc", str(did),
                               "origin_unknown_reported", raw, confidence=conf,
                               note="no country stated in document", language=lang))
                else:
                    code = normalize_country(raw)
                    add(_claim(did, page_no, line.strip(), "doc", str(did),
                               "origin_raw", raw, confidence=conf, language=lang,
                               note=f"normalized={code or 'unrecognized'}"))
                    if code:
                        add(_claim(did, page_no, line.strip(), "doc", str(did),
                                   "origin_country", code, value_type="country",
                                   confidence=conf, language=lang))

            for m in RE_ORIGIN_FR_WORD.finditer(page):
                raw = m.group(1).strip()
                code = country_from_location(raw)
                if code:
                    add(_claim(did, page_no, m.group(0).strip()[:160], "doc", str(did),
                               "origin_mill_location", code, value_type="country",
                               confidence=conf, language="fr",
                               note=f"mill/origin location: {raw}"))

            for m in RE_MELT_POUR.finditer(page):
                raw = m.group(1).strip()
                code = country_from_location(raw)
                line = page[max(0, m.start() - 30):m.end()].splitlines()[-1]
                add(_claim(did, page_no, line.strip(), "doc", str(did),
                           "origin_mill_location", code or raw, value_type="country",
                           confidence=conf, note=f"melt-and-pour location: {raw}",
                           language=lang))

        for page_no, page in enumerate(pages, start=1):
            for m in RE_INVOICE_NO.finditer(page):
                add(_claim(did, page_no, m.group(0).strip()[:160], "doc", str(did),
                           "invoice_no", m.group(1), confidence=base_conf))
                break
            for m in RE_CERT_NO.finditer(page):
                add(_claim(did, page_no, m.group(0).strip()[:160], "doc", str(did),
                           "cert_no", m.group(1), confidence=base_conf))
                break
            for m in RE_REPORT_NO.finditer(page):
                add(_claim(did, page_no, m.group(0).strip()[:160], "doc", str(did),
                           "report_no", m.group(1), confidence=base_conf))
                break
            for m in RE_HEAT_NO.finditer(page):
                add(_claim(did, page_no, m.group(0).strip()[:160], "doc", str(did),
                           "heat_no", m.group(1), confidence=base_conf))
                break
            for m in RE_EXPIRY.finditer(page):
                add(_claim(did, page_no, m.group(0).strip()[:160], "doc", str(did),
                           "cert_expiry_date", m.group(1), value_type="date",
                           confidence=base_conf))
                break
            for m in RE_ISSUE.finditer(page):
                add(_claim(did, page_no, m.group(0).strip()[:160], "doc", str(did),
                           "cert_issue_date", m.group(1), value_type="date",
                           confidence=base_conf))
                break
            for m in RE_DATE.finditer(page):
                add(_claim(did, page_no, m.group(0).strip()[:160], "doc", str(did),
                           "doc_date", m.group(1), value_type="date", confidence=base_conf))
                break
            for m in RE_CURRENCY.finditer(page):
                add(_claim(did, page_no, m.group(0).strip()[:160], "doc", str(did),
                           "currency", m.group(1), confidence=base_conf))
                break
            for m in RE_TOTAL_EN.finditer(page):
                add(_claim(did, page_no, m.group(0).strip()[:160], "doc", str(did),
                           "invoice_total", m.group(1), value_type="number",
                           confidence=base_conf))
                break
            for m in RE_PO_REF.finditer(page):
                add(_claim(did, page_no, m.group(0).strip()[:160], "doc", str(did),
                           "po_ref", m.group(1), confidence=base_conf))
                break

            company = None
            for line in page.splitlines()[:14]:
                ls = line.strip()
                if not ls or ls.startswith("[") or ls.startswith("#") or "=" in ls[:20]:
                    continue
                if RE_COMPANY_LINE.match(ls) and normalize_name(ls):
                    if not company:
                        company = ls
                    break
            if company:
                add(_claim(did, page_no, company, "doc", str(did), "company_line", company,
                           confidence=conf, note="document letterhead"))

            for pat, pred, val in (
                (RE_MARKETING_CAN, "marketing_claim", "100% Canadian-made"),
                (RE_MARKETING_ISO, "marketing_iso_claim", "ISO 9001:2015 certified"),
                (RE_MARKETING_DOMESTIC, "marketing_claim", "all inputs sourced from Canadian suppliers"),
                (RE_DEMAND_DPP, "demand_dpp", "Digital Product Passport referenced"),
                (RE_DEMAND_ORIGIN, "demand_cusma", "CUSMA certification of origin referenced"),
            ):
                if pred == "demand_cusma" and not RE_DEMAND_CUSMA.search(page):
                    continue
                match = pat.search(page)
                if match:
                    line = page[page.rfind("\n", 0, match.start()) + 1:].splitlines()[0]
                    add(_claim(did, page_no, line.strip(), "doc", str(did), pred, val,
                               confidence=conf, note="document reference"))

            for m in RE_UNCERTAIN.finditer(page):
                line = m.group(1).strip()[:200]
                ref = RE_BOM_REF.search(line)
                subj = ref.group(1) if ref else str(did)
                add(_claim(did, page_no, line, "input" if ref else "doc", subj,
                           "origin_uncertainty_reported", line, confidence=conf,
                           note="human states origin is unknown/unverifiable"))

            for m in RE_ATTACHMENT_ANY.finditer(page):
                add(_claim(did, page_no, m.group(0).strip()[:160], "doc", str(did),
                           "attachment_reference", m.group(1), confidence=conf,
                           note="document references an attachment"))
        return out


# ---------------------------------------------------------------- real client

SYSTEM_PROMPT = """You are a meticulous trade-document extraction engine.
Read the document text and return STRICT JSON: {"claims": [...]}.
Each claim: {"subject_type": one of "doc|supplier|input|bom_line|invoice|cert|customer|costsheet|demand",
 "subject_ref": key (use document id string for doc-level facts),
 "predicate": short snake_case name,
 "value": normalized value (ISO country codes for countries, ISO dates),
 "quote": VERBATIM substring copied from the document proving the value.
Rules:
- Quote must be copied EXACTLY from the text; if you cannot find a quote, do not emit the claim.
- Never guess, infer, or fill gaps. Missing data is NOT a claim.
- Origin statements that defer to an attachment: emit predicate "origin_attachment_ref" with the attachment id, and "origin_unknown_reported".
- French documents: extract in French, normalize countries to ISO codes.
Return only the JSON object."""


class OpenAICompatibleClient:
    def __init__(self, base_url: str, model: str, api_key: str,
                 temperature: float = 0.0, max_retries: int = 2, *, conn=None):
        self.base_url = base_url.rstrip("/")
        self.model = model
        self.api_key = api_key
        self.temperature = temperature
        self.max_retries = max_retries
        self.conn = conn
        self.name = "openai-compat"

    def _chat(self, user_text: str) -> str:
        payload = {
            "model": self.model,
            "temperature": self.temperature,
            "response_format": {"type": "json_object"},
            "messages": [
                {"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": user_text},
            ],
        }
        req = urllib.request.Request(
            self.base_url + "/chat/completions",
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json",
                     "Authorization": f"Bearer {self.api_key}"})
        with urllib.request.urlopen(req, timeout=180) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        return data["choices"][0]["message"]["content"]

    def extract(self, doc: dict, pages: list[str]) -> list[dict]:
        text = "\n\n".join(pages)[:60_000]
        user_text = f"DOCUMENT id={doc['id']} path={doc['path']}\n\n{text}"
        cached = None
        if self.conn is not None:
            settings = [self.base_url, self.model, self.temperature, SYSTEM_PROMPT, user_text]
            key = hashlib.sha256(json.dumps(settings).encode("utf-8")).hexdigest()
            cached = self.conn.execute("SELECT response FROM llm_cache WHERE key = ?", (key,)).fetchone()
        raw = cached[0] if cached is not None else self._chat(user_text)
        data = json.loads(raw)
        if not isinstance(data, dict) or not isinstance(data.get("claims"), list):
            raise ValueError("Extraction response must contain a claims list.")
        claims_out: list[dict] = []
        for c in data["claims"]:
            quote = (c.get("quote") or "").strip()
            page_no = None
            for i, p in enumerate(pages, start=1):
                if quote and quote in p:
                    page_no = i
                    break
            conf = c.get("confidence", "medium") if page_no else "low"
            claims_out.append(_claim(
                doc["id"], page_no or 1, quote or "",
                c.get("subject_type", "doc"), str(c.get("subject_ref", doc["id"])),
                c.get("predicate", ""), c.get("value", ""), confidence=conf,
                note="" if page_no else "model quote not located verbatim - low confidence"))
        if self.conn is not None and cached is None:
            # The pipeline commits this result together with the document's claims.
            self.conn.execute("INSERT OR IGNORE INTO llm_cache (key, response, created_at) VALUES (?, ?, ?)",
                              (key, raw, now()))
        return claims_out


def make_client(cfg_llm: dict, api_key: str | None = None, *, conn=None):
    provider = (cfg_llm.get("provider") or "mock").lower()
    if provider == "openai-compat" and cfg_llm.get("base_url") and cfg_llm.get("model"):
        import os
        key = api_key or os.environ.get(cfg_llm.get("api_key_env", "LLM_API_KEY"), "")
        return OpenAICompatibleClient(cfg_llm["base_url"], cfg_llm["model"], key,
                                      cfg_llm.get("temperature", 0),
                                      int(cfg_llm.get("max_retries", 2)), conn=conn)
    return MockLLM()
