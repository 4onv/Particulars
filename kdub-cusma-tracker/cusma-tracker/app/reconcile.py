"""Reconciliation: build entities, attach evidence to inputs, resolve origin
status, and raise flags. Flags are derived facts - rebuildable at any time -
and acknowledged/resolved states survive rebuilds.

Every flag message cites documents. The reconciler never decides anything:
status "conflict" means "humans must look", never "the answer is X".
"""
from __future__ import annotations

import difflib
import json
import math
import re
from datetime import date, datetime, timedelta
from pathlib import PurePosixPath

from .db import audit, kv_get, kv_set, now, usd_cad_rate
from .countries import normalize_country, strip_accents
from .llm import name_similarity
from .readers import OCR_MARKER

def _q(s) -> str:
    return (s or "").strip()


def _d(s):
    try:
        return datetime.strptime(_q(s)[:10], "%Y-%m-%d").date()
    except Exception:
        return None


def _revision_order(code):
    # Keep letter runs in order and compare each numeric run by magnitude (e.g. B2.10 > B2.9).
    parts = re.split(r"([0-9]+)", code.casefold())
    numbers = [value.lstrip("0") for value in parts[1::2]]
    parts[1::2] = [(len(value), value) for value in numbers]
    return parts, code


def nonnegative_number(value):
    try:
        result = float(value)
    except (TypeError, ValueError):
        return None
    return result if math.isfinite(result) and result >= 0 else None


# ------------------------------------------------------------------ main entry

def reconcile(conn, cfg, rules, actor: str = "pipeline", *, commit=True) -> dict:
    today = date.today()
    pl = cfg.product_line
    regional = set(rules.get("regional_countries", ["CA", "US", "MX"]))

    # Open browser tabs may still hold old action URLs. Keep IDs for the same
    # finding and never give a retired ID to a different one.
    def flag_key(kind, subject, message):
        if kind == "EXPIRED_CERT":
            message = re.sub(r"\(\d+ days ago\)", "", message)
            message = message.removesuffix(" The company publicly claims ISO 9001:2015 certification.")
        elif kind == "MISSING_DOCUMENT" and message.startswith("AP register lists invoice "):
            row = re.match(r"^(.*?\(vendor .+?, amount .+?, note: '.*?'\))\.", message)
            if row:
                return kind, "AP register", row[1]
        elif kind == "UNKNOWN_ORIGIN":
            message = message.replace("invoice refers to an attachment that is not in the vault and staff "
                                      "email states origin is unknown", "a source reports uncertainty or "
                                      "refers to a separate origin attachment")
        return kind, subject, message

    prior = {flag_key(r["kind"], r["subject_ref"], r["message"]): r
             for r in conn.execute("SELECT * FROM flags")}
    last_flag = max([int(kv_get(conn, "last_flag_id", "0"))] + [r["id"] for r in prior.values()])
    conn.execute("DELETE FROM flags")
    conn.execute("DELETE FROM inputs")
    conn.execute("DELETE FROM suppliers")
    kept_hs = {}
    for r in conn.execute("SELECT * FROM hs_suggestions"):
        kept_hs[(r["subject_ref"], r["hs_code"])] = dict(r)
    conn.execute("DELETE FROM hs_suggestions")

    flag_rows = {}

    def add_flag(kind, severity, stype, sref, message, doc_id=None, claim_id=None, documents=()):
        row = flag_rows.setdefault(flag_key(kind, str(sref), message), {
            "kind": kind, "severity": severity, "subject_type": stype,
            "subject_ref": str(sref), "message": message,
            "evidence_doc_id": doc_id, "evidence_claim_id": claim_id, "documents": set(),
        })
        if doc_id is not None:
            row["documents"].add(doc_id)
        row["documents"].update(d for d in documents if d is not None)

    suppliers = _build_suppliers(conn)
    doc2sup, issuers = _link_docs_to_suppliers(conn, suppliers)

    inputs, current_eff = _build_inputs(conn, cfg, pl, suppliers, add_flag)
    stale_docs = _check_stale(conn, current_eff, cfg, add_flag)
    _attach_evidence(conn, inputs, doc2sup, suppliers, stale_docs, issuers)
    _resolve_inputs(conn, inputs, add_flag, regional)

    _check_certs(conn, today, add_flag)
    _check_duplicates(conn, doc2sup, add_flag)
    unreadable_invoices = _check_ap(conn, doc2sup, add_flag)
    _check_attachment_refs(conn, inputs, add_flag)
    _check_marketing(conn, suppliers, inputs, pl, add_flag)
    _check_currency(conn, inputs, cfg, add_flag)
    _check_noise(conn, add_flag, unreadable_invoices)

    for key, row in flag_rows.items():
        old = prior.get(key)
        if not old:
            last_flag += 1
        conn.execute(
            "INSERT INTO flags (id, kind, severity, subject_type, subject_ref, message,"
            " evidence_doc_id, evidence_claim_id, status, created_at, resolved_at)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (old["id"] if old else last_flag, row["kind"], row["severity"], row["subject_type"], row["subject_ref"],
             row["message"], row["evidence_doc_id"], row["evidence_claim_id"],
             old["status"] if old else "open", old["created_at"] if old else now(),
             old["resolved_at"] if old else None))
        fid = old["id"] if old else last_flag
        conn.executemany("INSERT INTO flag_documents(flag_id,doc_id) VALUES (?,?)",
                         ((fid, d) for d in row["documents"]))
    kv_set(conn, "last_flag_id", str(last_flag), commit=False)

    _seed_hs(conn, rules, pl, inputs, kept_hs)

    counts: dict[str, int] = {}
    for r in conn.execute("SELECT kind, COUNT(*) AS n FROM flags GROUP BY kind"):
        counts[r["kind"]] = r["n"]
    audit(conn, actor, "reconcile", "product_line", pl, None,
          {"flags": len(flag_rows), "inputs": len(inputs), "by_kind": counts}, commit=False)
    if commit:
        conn.commit()
    return {"flags": len(flag_rows), "inputs": len(inputs), "by_kind": counts,
            "current_eff_date": current_eff}


# ------------------------------------------------------------------ suppliers

def _build_suppliers(conn) -> dict:
    suppliers: dict[str, dict] = {}
    for c in conn.execute(
            "SELECT * FROM active_claims WHERE subject_type = 'supplier' ORDER BY id"):
        code = _q(c["subject_ref"]).upper()
        if not code:
            continue
        s = suppliers.setdefault(code, {"vendor_code": code, "name": "", "country": None,
                                        "currency": None, "claims": [], "source_docs": {}})
        if c["predicate"] == "name" and _q(c["value"]):
            s["name"] = _q(c["value"])
        elif c["predicate"] == "country" and _q(c["value"]):
            s["country"] = normalize_country(c["value"]) or _q(c["value"]).upper()
            s["source_docs"]["country"] = c["doc_id"]
        elif c["predicate"] == "currency" and _q(c["value"]):
            s["currency"] = _q(c["value"]).upper()
            s["source_docs"]["currency"] = c["doc_id"]
        s["claims"].append(c["id"])
    out = {}
    for code, s in suppliers.items():
        cur = conn.execute(
            "INSERT INTO suppliers (vendor_code, name, normalized_name, country, currency, provenance)"
            " VALUES (?, ?, ?, ?, ?, ?)",
            (code, s["name"], s["name"].lower(), s["country"], s["currency"],
             json.dumps({"claim_ids": s["claims"]})))
        s["id"] = cur.lastrowid
        out[code] = s
    return out


def _link_docs_to_suppliers(conn, suppliers):
    doc2sup: dict[int, str] = {}
    rows = conn.execute(
        "SELECT doc_id, MIN(value) AS company FROM active_claims"
        " WHERE subject_type = 'doc' AND predicate = 'company_line'"
        " GROUP BY doc_id").fetchall()
    for r in rows:
        best, best_score = None, 0.0
        for code, s in suppliers.items():
            score = name_similarity(r["company"] or "", s.get("name", ""))
            if score > best_score:
                best, best_score = code, score
        if best is not None and best_score >= 0.75:
            doc2sup[r["doc_id"]] = best
    # In extracted invoice tables a billing address can be mistaken for a
    # company line. An exact supplier masthead takes precedence over fuzzy text.
    def issuer_key(text):
        return re.sub(r"[^a-z0-9]", "", strip_accents(text).lower())

    issuers, confirmed = {}, {}
    for code, supplier in suppliers.items():
        name = issuer_key(supplier["name"])
        if name:
            issuers.setdefault(name, []).append(code)
    for doc in conn.execute("SELECT id, meta_json FROM docs WHERE duplicate_of IS NULL"
                            " AND kind IN ('pdf','img','txt','docx')"):
        pages = json.loads(doc["meta_json"] or "{}").get("pages") or []
        if pages:
            first = next((line for line in pages[0].splitlines()
                          if line.strip() and not line.startswith("[Local OCR")), "")
            matched = issuers.get(issuer_key(first), [])
            if len(matched) == 1:
                doc2sup[doc["id"]] = matched[0]
                confirmed[doc["id"]] = matched[0]
    return doc2sup, confirmed


# ------------------------------------------------------------------ inputs

def _build_inputs(conn, cfg, pl, suppliers, add_flag):
    revs: dict[str, dict] = {}
    # All fields from a structured BOM row cite the same source line. The same
    # component can also occur in a different assembly, even on the same page.
    for c in conn.execute("""
            SELECT c.* FROM active_claims c
            WHERE c.subject_type = 'bom_line' AND c.predicate != 'parent_item'
              AND EXISTS (
                SELECT 1 FROM active_claims p WHERE p.subject_type = 'bom_line'
                  AND p.predicate = 'parent_item' AND upper(trim(p.value)) = upper(?)
                  AND p.doc_id = c.doc_id AND p.page = c.page
                  AND p.subject_ref = c.subject_ref AND p.quote = c.quote)
            ORDER BY c.id""", (pl,)):
        m = re.search(r"rev=([A-Za-z0-9]+)", c["note"] or "")
        mapped = (c["note"] or "").startswith("mapped BOM rev=")
        if mapped:
            rev = c["note"].removeprefix("mapped BOM rev=").strip() or "?"
        else:
            rev = m.group(1) if m else "?"
        comp = _q(c["subject_ref"])
        if not comp:
            continue
        revision = revs.setdefault(rev, {"eff": None, "comps": {}, "documents": set()})
        revision["documents"].add(c["doc_id"])
        slot = revision["comps"].setdefault(comp, {"source_docs": {}})
        if c["predicate"] == "eff_date" and _d(c["value"]):
            revs[rev]["eff"] = _q(c["value"])
        slot[c["predicate"]] = _q(c["value"])
        slot["source_docs"][c["predicate"]] = c["doc_id"]
        if mapped:
            slot["mapped_table"] = True
        if c["predicate"] == "bom_origin_statement":
            slot["bom_citation"] = dict(c)
        elif c["predicate"] == "hs_suggestion":
            slot["hs_citation"] = dict(c)

    if not revs:
        add_flag("NO_BOM", "high", "product_line", pl,
                 f"No BOM evidence found for product line {pl} - cannot compute content.")
        return {}, None

    current_rev = max(revs, key=lambda code: (revs[code]["eff"] or "", _revision_order(code)))
    current = revs[current_rev]
    current_eff = _d(current["eff"]) or date.today()

    for legacy_rev, legacy in revs.items():
        if legacy_rev == current_rev:
            continue
        notes = []
        for comp, cur in current["comps"].items():
            old = legacy["comps"].get(comp)
            if not old:
                notes.append(f"{comp}: present in {current_rev} only (added)")
            elif old.get("std_cost") and cur.get("std_cost") and old["std_cost"] != cur["std_cost"]:
                notes.append(f"{comp}: std_cost {old['std_cost']} -> {cur['std_cost']}")
        for comp, old in legacy["comps"].items():
            if comp not in current["comps"]:
                notes.append(f"{comp}: dropped in {current_rev}")
        if legacy.get("eff"):
            notes.append(f"legacy eff_date {legacy['eff']} vs current {current['eff']}")
        add_flag("REVISION_CONFLICT", "info", "product_line", pl,
                 f"Superseded BOM revision '{legacy_rev}' exists; '{current_rev}' is current. "
                 f"Only '{current_rev}' feeds calculations. Differences: " + "; ".join(notes[:6]),
                 documents=legacy["documents"] | current["documents"])

    inputs: dict[str, dict] = {}
    for comp, row in current["comps"].items():
        vendor_code = _q(row.get("vendor_code")).upper() or None
        if not vendor_code and row.get("supplier_name"):
            alias = cfg.supplier_aliases.get(row["supplier_name"], "")
            if alias in suppliers:
                vendor_code = alias
        if not vendor_code and row.get("supplier_name"):
            matches = [code for code, supplier in suppliers.items()
                       if name_similarity(supplier["name"], row["supplier_name"]) >= .92]
            if len(matches) == 1:
                vendor_code = matches[0]
        sup = suppliers.get(vendor_code) if vendor_code else None
        currency = row.get("cost_currency") or (sup or {}).get("currency")
        qty = nonnegative_number(row.get("qty_per"))
        std = nonnegative_number(row.get("std_cost"))
        ext = nonnegative_number(row.get("ext_std_cost"))
        if ext is None and qty is not None and std is not None:
            ext = qty * std
        data = {
            "product_line": pl, "component_item": comp,
            "description": row.get("component_desc", ""),
            "qty_per": qty, "uom": row.get("uom", ""), "std_cost": std,
            "ext_std_cost": ext, "currency": currency, "vendor_code": vendor_code,
            "supplier_id": (sup or {}).get("id"), "revision": current_rev,
            "eff_date": current["eff"] or "", "evidence": [],
            "status": None, "origin": None, "bom_citation": row.get("bom_citation"),
            "hs_citation": row.get("hs_citation"),
            "workbook_bom": "cost_currency" in row or row.get("mapped_table", False),
            "currency_doc": (row["source_docs"].get("cost_currency") if row.get("cost_currency")
                             else (sup or {}).get("source_docs", {}).get("currency")),
        }
        cur = conn.execute(
            "INSERT INTO inputs (product_line, component_item, description, qty_per, uom,"
            " std_cost, ext_std_cost, currency, vendor_code, supplier_id, revision, eff_date,"
            " evidence_json) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (pl, comp, data["description"], qty, data["uom"], std, ext, currency,
             vendor_code, data["supplier_id"], current_rev, data["eff_date"], "[]"))
        data["id"] = cur.lastrowid
        inputs[comp] = data

    missing_vendor_docs = {v["source_docs"]["vendor_code"] for v in current["comps"].values()
                           if v.get("vendor_code") and v["vendor_code"].upper() not in suppliers}
    if missing_vendor_docs:
        add_flag("UNKNOWN_VENDOR", "medium", "product_line", pl,
                 f"Current BOM references vendor code(s) not present in any vendor master claim.", documents=missing_vendor_docs)
    return inputs, current["eff"]


# ------------------------------------------------------------------ evidence

def _attach_evidence(conn, inputs, doc2sup, suppliers, stale_docs, issuers):
    doc_claims: dict[int, dict] = {}
    for c in conn.execute(
            "SELECT c.* FROM claims c JOIN docs d ON d.id=c.doc_id"
            " WHERE c.subject_type = 'doc' AND d.duplicate_of IS NULL ORDER BY c.id"):
        doc_claims.setdefault(c["doc_id"], {}).setdefault(c["predicate"], []).append(c)

    comp_by_vendor: dict[str, list[str]] = {}
    for comp, data in inputs.items():
        if data.get("vendor_code"):
            comp_by_vendor.setdefault(data["vendor_code"], []).append(comp)

    # Multi-product workbooks can use the same supplier across assemblies.
    # A supplier match alone cannot assign a document's origin statement to a part.
    document_parts = {}
    part_ids = {r[0].upper() for r in conn.execute(
        "SELECT DISTINCT subject_ref FROM active_claims WHERE subject_type='bom_line'"
    )} if any(i["workbook_bom"] for i in inputs.values()) else set()
    ocr_pages = set()
    for doc in conn.execute("SELECT id, meta_json, kind FROM docs WHERE duplicate_of IS NULL"):
        meta = json.loads(doc["meta_json"] or "{}")
        pages = meta.get("pages", [])
        for n, page in enumerate(pages, 1):
            if page.lstrip().startswith(OCR_MARKER) or meta.get("hints", {}).get("ocr"):
                ocr_pages.add((doc["id"], n))
        if part_ids and (doc["id"] in doc2sup or doc["kind"] in ("pdf", "docx", "img")):
            source = "\n".join(pages).upper()
            document_parts[doc["id"]] = {part for part in part_ids if re.search(
                r"(?<![\w-])" + re.escape(part) + r"(?![\w-])", source)}

    def unreviewed_ocr(claim):
        return (claim["doc_id"], claim["page"]) in ocr_pages and claim["status"] != "approved"

    def source(claim, kind, country=None, **extra):
        return {"type": kind, "raw": claim["value"], "doc_id": claim["doc_id"],
                "country": country, "path": "", "page": claim["page"], "quote": claim["quote"],
                "claim_id": claim["id"], "claims_status": claim["status"], "language": claim["language"],
                "confidence": claim["confidence"], **extra}

    # A heat can appear in more than one invoice. Only bridge it to a mill
    # certificate if all current item references from that issuer agree.
    heat_items = {}
    input_claims = {}
    for claim in conn.execute("SELECT c.* FROM claims c JOIN docs d ON d.id=c.doc_id"
                              " WHERE c.subject_type='input' AND d.duplicate_of IS NULL ORDER BY c.id"):
        input_claims.setdefault(claim["subject_ref"].upper(), []).append(claim)
    for claim in conn.execute("SELECT * FROM active_claims WHERE predicate='invoice_item_heat'"):
        vendor = issuers.get(claim["doc_id"])
        if vendor and claim["doc_id"] not in stale_docs:
            heat_items.setdefault((vendor, claim["value"]), {}).setdefault(claim["subject_ref"].upper(), []).append(claim)

    for comp, data in inputs.items():
        evidence = []
        bom = data["bom_citation"]
        if bom:
            evidence.append({"type": "draft", "raw": bom["value"], "country": normalize_country(bom["value"]),
                             "doc_id": bom["doc_id"], "path": "", "page": bom["page"], "quote": bom["quote"],
                             "claim_id": bom["id"], "claims_status": bom["status"],
                             "language": bom["language"], "confidence": "unverified BOM entry"})
        vendor = data.get("vendor_code")
        linked_docs = []
        if vendor:
            linked_docs = [d for d, v in doc2sup.items() if v == vendor]
        if data["workbook_bom"]:
            linked_docs = sorted(set(linked_docs) | {did for did, parts in document_parts.items()
                                 if comp.upper() in parts and did in doc_claims})
        for did in linked_docs:
            preds = doc_claims.get(did, {})
            doc_row = conn.execute("SELECT path FROM docs WHERE id = ?", (did,)).fetchone()
            path = doc_row["path"] if doc_row else str(did)
            has_multiple = len(comp_by_vendor.get(vendor, [])) > 1
            matched_part = False
            if data["workbook_bom"]:
                matched = document_parts.get(did, set())
                if matched and comp.upper() not in matched:
                    continue
                matched_part = matched == {comp.upper()}
                has_multiple = not matched_part or not vendor or doc2sup.get(did) != vendor
                mill_origins = preds.get("mill_manufacture_country", [])
                heats = [h for h in preds.get("mill_heat_id", []) if h["status"] != "rejected"]
                if (mill_origins and len({h["value"] for h in heats}) == 1 and vendor
                        and issuers.get(did) == vendor and did not in stale_docs):
                    linked = heat_items.get((vendor, heats[0]["value"]), {})
                    if set(linked) == {comp.upper()}:
                        for claim in linked[comp.upper()]:
                            evidence.append(source(claim, "invoice_heat"))
                        mill_heat = min(heats, key=unreviewed_ocr)
                        evidence.append(source(mill_heat, "mill_heat"))
                        needs_readback = unreviewed_ocr(mill_heat) or all(
                            unreviewed_ocr(link) for link in linked[comp.upper()])
                        for claim in mill_origins:
                            evidence.append(source(claim, "mill", claim["value"], matched_part=True,
                                                   ocr_link_pending=needs_readback))
                if has_multiple and not any(preds.get(kind) for kind in
                                            ("origin_country", "origin_mill_location", "origin_attachment_ref")):
                    continue

            for c in preds.get("origin_country", []):
                evidence.append({
                    "type": "origin", "country": normalize_country(c["value"]),
                    "raw": _q(c["value"]), "doc_id": did, "path": path,
                    "page": c["page"], "quote": c["quote"], "claim_id": c["id"],
                    "claims_status": c["status"], "language": c["language"],
                    "confidence": c["confidence"], "pending_check": has_multiple,
                    "matched_part": matched_part,
                })
            for c in preds.get("origin_mill_location", []):
                val = _q(c["value"])
                evidence.append({
                    "type": "mill", "country": normalize_country(val),
                    "raw": _q(c["note"] or val), "doc_id": did, "path": path,
                    "page": c["page"], "quote": c["quote"], "claim_id": c["id"],
                    "claims_status": c["status"], "language": c["language"],
                    "confidence": c["confidence"], "pending_check": has_multiple,
                    "matched_part": matched_part,
                })
            for c in preds.get("origin_attachment_ref", []):
                evidence.append({
                    "type": "attachment_ref", "country": None, "raw": _q(c["value"]),
                    "doc_id": did, "path": path, "page": c["page"], "quote": c["quote"],
                    "claim_id": c["id"], "claims_status": c["status"],
                    "language": c["language"], "confidence": c["confidence"], "pending_check": has_multiple,
                })
            for c in preds.get("invoice_no", []):
                evidence.append({
                    "type": "invoice_no", "country": None, "raw": _q(c["value"]),
                    "doc_id": did, "path": path, "page": c["page"], "quote": c["quote"],
                    "claim_id": c["id"], "claims_status": c["status"],
                    "language": c["language"], "confidence": c["confidence"],
                })

        for c in input_claims.get(comp.upper(), []):
            if c["predicate"] == "invoice_item_country":
                evidence.append(source(c, "origin", c["value"], matched_part=True,
                                       pending_check=not vendor or issuers.get(c["doc_id"]) != vendor))
            elif c["predicate"] == "draft_origin_country":
                evidence.append({
                    "type": "draft", "country": normalize_country(_q(c["value"]).rstrip(" ?")),
                    "raw": _q(c["value"]),
                    "doc_id": c["doc_id"], "path": "", "page": c["page"],
                    "quote": c["quote"], "claim_id": c["id"],
                    "claims_status": c["status"], "language": c["language"],
                    "confidence": c["confidence"],
                })
            elif c["predicate"] == "origin_uncertainty_reported":
                evidence.append({
                    "type": "uncertainty", "country": None, "raw": _q(c["value"]),
                    "doc_id": c["doc_id"], "path": "", "page": c["page"],
                    "quote": c["quote"], "claim_id": c["id"],
                    "claims_status": c["status"], "language": c["language"],
                    "confidence": c["confidence"],
                })

        current_refs = {e["claim_id"] for e in evidence if e["type"] == "attachment_ref"
                        and e["claims_status"] != "rejected" and e["doc_id"] not in stale_docs}
        seen_refs = set()
        for reply in conn.execute(
                "SELECT r.*, d.path, c.value, c.quote, c.status FROM supplier_responses r"
                " JOIN docs d ON d.id=r.doc_id LEFT JOIN claims c ON c.id=r.claim_id"
                " WHERE r.product_line=? AND r.component=? ORDER BY r.doc_id DESC",
                (data["product_line"], comp)):
            ref_id = reply["source_claim_id"]
            evidence.append({
                "type": "origin" if reply["claim_id"] else "supplier_reply",
                "raw": reply["title"], "path": reply["path"], "doc_id": reply["doc_id"], "page": 1,
                "quote": reply["quote"] or "", "country": reply["value"], "claim_id": reply["claim_id"],
                "claims_status": reply["status"], "confidence": "human-reviewed" if reply["status"] == "approved" else "unverified",
                "language": "und", "source_claim_id": ref_id, "historical": ref_id in seen_refs or ref_id not in current_refs,
                "awaiting_review": reply["status"] != "approved",
            })
            seen_refs.add(ref_id)

        if data.get("vendor_code"):
            sup = suppliers.get(data["vendor_code"], {})
            evidence.append({
                "type": "domicile", "country": sup.get("country"),
                "raw": f"vendor master domicile: {sup.get('name', data['vendor_code'])}",
                "doc_id": None, "path": "vendor master", "page": 1,
                "quote": "", "claim_id": None, "claims_status": None,
                "language": "en", "confidence": "info",
            })
        data["evidence"] = evidence
        paths = {e["path"] for e in evidence if e["path"]}
        for e in evidence:
            if (e["doc_id"], e["page"]) in ocr_pages:
                e["ocr_transcription"] = True
            if e.get("doc_id") in stale_docs:
                e["historical"] = True
            if e["doc_id"]:
                dr = conn.execute("SELECT path FROM docs WHERE id = ?", (e["doc_id"],)).fetchone()
                if dr:
                    e["path"] = dr["path"]
                    paths.add(dr["path"])


def ocr_review_needed(e):
    return bool(e.get("ocr_link_pending") or (e.get("ocr_transcription") and e.get("claims_status") != "approved"))


def usable_origin_evidence(evidence):
    """Keep declined and historical citations visible without counting them as proof."""
    return [e for e in evidence if e["type"] in ("origin", "mill") and e.get("country")
            and e.get("claims_status") != "rejected" and not e.get("historical")
            and not ocr_review_needed(e)
            and not e.get("pending_check") and not e.get("awaiting_review")]


def input_flag_documents(kind, evidence):
    active = [e for e in evidence if e.get("claims_status") != "rejected" and not e.get("historical")]
    origins = usable_origin_evidence(active)
    drafts = [e for e in active if e["type"] == "draft" and e.get("country")]
    if kind == "CONFLICT_ORIGIN":
        sources = origins + drafts
    elif kind == "DRAFT_CONFLICT":
        codes = {e["country"] for e in origins}
        sources = origins + [e for e in drafts if e["country"] not in codes]
    elif kind == "DRAFT_UNVERIFIED":
        sources = drafts
    elif kind == "UNKNOWN_ORIGIN":
        sources = [e for e in active if e["type"] in ("attachment_ref", "uncertainty", "supplier_reply")
                   or e.get("source_claim_id") or (e["type"] in ("origin", "mill") and ocr_review_needed(e))]
    else:
        return set()
    return {e["doc_id"] for e in sources if e.get("doc_id")}


def backfill_flag_documents(conn):
    """Recover explicit persisted citations on a v1 DB without rerunning its pipeline."""
    conn.execute("INSERT OR IGNORE INTO flag_documents SELECT f.id,d.id FROM flags f"
                 " JOIN docs d ON d.id=f.evidence_doc_id")
    conn.execute("INSERT OR IGNORE INTO flag_documents SELECT f.id,c.doc_id FROM flags f"
                 " JOIN claims c ON c.id=f.evidence_claim_id JOIN docs d ON d.id=c.doc_id")
    conn.execute("INSERT OR IGNORE INTO flag_documents SELECT f.id,original.id FROM flags f"
                 " JOIN docs copy ON copy.id=f.evidence_doc_id JOIN docs original ON original.id=copy.duplicate_of"
                 " WHERE f.kind='DUPLICATE_FILE'")
    for row in conn.execute("SELECT f.id,f.kind,i.evidence_json FROM flags f JOIN inputs i ON i.component_item=f.subject_ref"
                            " WHERE f.kind IN ('CONFLICT_ORIGIN','DRAFT_CONFLICT','DRAFT_UNVERIFIED','UNKNOWN_ORIGIN')"):
        docs = input_flag_documents(row["kind"], json.loads(row["evidence_json"] or "[]"))
        conn.executemany("INSERT OR IGNORE INTO flag_documents SELECT ?,id FROM docs WHERE id=?",
                         ((row["id"], d) for d in docs))


def _resolve_inputs(conn, inputs, add_flag, regional):
    for comp, data in inputs.items():
        doc_evidence = usable_origin_evidence(data["evidence"])
        codes = sorted({e["country"] for e in doc_evidence})
        approved = [e for e in doc_evidence if e["claims_status"] == "approved"]

        if len(codes) > 1:
            data["status"], data["origin"] = "conflict", None
        elif len(codes) == 1:
            data["origin"] = codes[0]
            data["status"] = "verified" if approved else "declared"
        else:
            data["status"], data["origin"] = "unknown", None

        upd = conn.execute(
            "UPDATE inputs SET status = ?, origin_country = ?, evidence_json = ? WHERE id = ?",
            (data["status"], data["origin"], json.dumps(data["evidence"], ensure_ascii=False),
             data["id"]))

        active = [e for e in data["evidence"] if e.get("claims_status") != "rejected" and not e.get("historical")]
        drafts = [e for e in active if e["type"] == "draft" and e.get("country")]
        uncertain = [e for e in active if e["type"] in ("attachment_ref", "uncertainty")]

        if len(codes) > 1:
            cited = "; ".join(f"{e['path']} p{e['page']}: {e['country']}"
                             for e in doc_evidence[:4])
            draft_note = f" Human draft agrees with {sorted({e['country'] for e in drafts})}." if drafts else ""
            add_flag("CONFLICT_ORIGIN", "high", "input", comp,
                     f"Conflicting origin evidence for {comp}: documents state {codes}. "
                     f"Person must resolve. Evidence: {cited}.{draft_note}",
                     doc_evidence[0]["doc_id"], doc_evidence[0]["claim_id"],
                     documents=input_flag_documents("CONFLICT_ORIGIN", active))
        elif len(codes) == 0:
            sev = "high" if uncertain else "medium"
            pending_ocr = next((e for e in active if e["type"] in ("origin", "mill")
                                and e.get("country") and ocr_review_needed(e)), None)
            citation = pending_ocr or next(iter(uncertain), {})
            if any(e.get("source_claim_id") and not e.get("historical") for e in data["evidence"]):
                why = " a supplier reply is on file but has no verified origin citation"
            elif pending_ocr:
                why = " a scanned origin or lot reference needs a reviewer to check the transcription"
            elif uncertain:
                why = " a source reports uncertainty or refers to a separate origin attachment"
            else:
                why = " no origin document found; only vendor domicile/draft data"
            add_flag("UNKNOWN_ORIGIN", sev, "input", comp,
                     f"Origin of {comp} is unknown -{why}. Excluded from confident claims.",
                     citation.get("doc_id"), citation.get("claim_id"),
                     documents=input_flag_documents("UNKNOWN_ORIGIN", active))
            if drafts:
                dv = sorted({e["country"] for e in drafts})
                add_flag("DRAFT_UNVERIFIED", "low", "input", comp,
                         f"Human draft asserts origin {dv} for {comp} with no documentary "
                         f"support. Draft never counts as evidence.", documents=input_flag_documents("DRAFT_UNVERIFIED", active))
        elif drafts and any(d["country"] not in codes for d in drafts):
            d0 = [d for d in drafts if d["country"] not in codes][0]
            add_flag("DRAFT_CONFLICT", "low", "input", comp,
                     f"Human draft tracks {comp} as {d0['country']} but documents state "
                     f"{codes[0]}. Check which is right before certifying.", documents=input_flag_documents("DRAFT_CONFLICT", active))


# ------------------------------------------------------------------ checks

def _check_certs(conn, today, add_flag):
    for c in conn.execute(
            "SELECT * FROM active_claims WHERE predicate = 'cert_expiry_date'"):
        exp = _d(c["value"])
        if not exp:
            continue
        doc = conn.execute("SELECT path FROM docs WHERE id = ?", (c["doc_id"],)).fetchone()
        path = doc["path"] if doc else "?"
        if exp < today:
            add_flag("EXPIRED_CERT", "high", "cert", path,
                     f"Certificate referenced in {path} expired {c['value']} "
                     f"({(today - exp).days} days ago).",
                     c["doc_id"], c["id"])
        else:
            add_flag("CERT_VALID_UNTIL", "info", "cert", path,
                     f"Certificate in {path} valid until {c['value']}.",
                     c["doc_id"], c["id"])


def _check_duplicates(conn, doc2sup, add_flag):
    for d in conn.execute("SELECT * FROM docs WHERE duplicate_of IS NOT NULL"):
        canon = conn.execute("SELECT path FROM docs WHERE id = ?", (d["duplicate_of"],)).fetchone()
        add_flag("DUPLICATE_FILE", "low", "doc", d["path"],
                 f"{d['path']} is byte-identical (same SHA-256) to "
                 f"{canon['path'] if canon else '?'} - kept one canonical copy, "
                 f"excluded duplicate from analysis.",
                 d["id"], documents=[d["duplicate_of"]])

    inv = {}
    for c in conn.execute(
            "SELECT c.*, d.path AS dpath, d.meta_json FROM active_claims c JOIN docs d ON d.id = c.doc_id"
            " WHERE c.predicate = 'invoice_no' AND d.duplicate_of IS NULL"):
        hints = json.loads(c["meta_json"] or "{}").get("hints", {})
        scan = bool(hints.get("scan") or hints.get("ocr") or hints.get("copy"))
        if _q(c["value"]):
            inv[c["doc_id"]] = (c["value"].upper(), c["dpath"], scan)
    confusables = str.maketrans({"O": "0", "I": "1", "L": "1", "S": "5", "B": "8"})
    for d1, (v1, p1, scan1) in inv.items():
        for d2, (v2, p2, scan2) in inv.items():
            if d1 >= d2 or not (scan1 or scan2) or v1 == v2:
                continue
            if doc2sup.get(d1) != doc2sup.get(d2) or doc2sup.get(d1) is None:
                continue
            # Sequential invoice numbers and explicit revision suffixes identify
            # different documents. Only flag plausible OCR substitutions.
            if v1.translate(confusables) == v2.translate(confusables):
                ratio = difflib.SequenceMatcher(None, v1, v2).ratio()
                add_flag("NEAR_DUPLICATE", "low", "doc", p2,
                         f"{p2} looks like a scanned/degraded copy of {p1} "
                         f"(invoice {v2} vs {v1}, similarity {ratio:.2f}). "
                         f"Verify OCR quality; low-confidence citations from it.",
                         d2, documents=[d1])


def _check_ap(conn, doc2sup, add_flag):
    aliases = {}
    for c in conn.execute("SELECT subject_ref, value FROM active_claims WHERE predicate='vendor_alias'"):
        aliases.setdefault(_q(c["value"]).upper(), set()).add(_q(c["subject_ref"]).upper())
    rows = {}
    for c in conn.execute(
            "SELECT * FROM active_claims WHERE subject_type = 'ap_entry' ORDER BY id"):
        # Supplier A and supplier B can both issue the same invoice number.
        slot = rows.setdefault((c["doc_id"], c["page"], c["quote"]), {"source": c})
        if c["predicate"] in ("vendor_code", "date", "amount", "currency", "note"):
            slot[c["predicate"]] = _q(c["value"])
    indexed = {}
    # The same invoice reference can be printed on a packing list or quoted in
    # an email. Preserve those citations without treating them as supplier invoices.
    invoice_title = re.compile(r"^(?:(?:commercial|tax|supplier)\s+invoice|invoice|facture|factura)\b", re.I)
    supporting_title = re.compile(r"^(?:packing list|bon de livraison|liste de colisage|delivery note|"
                                  r"statement of account|relevé de compte|bill of lading|purchase order)\b", re.I)
    for c in conn.execute(
            "SELECT c.doc_id,c.value,d.kind,d.meta_json FROM active_claims c JOIN docs d ON d.id=c.doc_id"
            " WHERE c.predicate='invoice_no' AND c.subject_type='doc' AND d.kind IN ('pdf','img','txt','docx','xlsx')"):
        pages = json.loads(c["meta_json"] or "{}").get("pages") or [""]
        heading = next((line for line in (raw.strip() for raw in pages[0].splitlines()[:24])
                        if invoice_title.match(line) or supporting_title.match(line)), "")
        if supporting_title.match(heading):
            continue
        indexed.setdefault(_q(c["value"]).upper(), set()).add(doc2sup.get(c["doc_id"]))
    unreadable = {}
    for d in conn.execute("SELECT id,path,meta_json FROM docs WHERE duplicate_of IS NULL AND kind IN ('pdf','img')"):
        meta = json.loads(d["meta_json"] or "{}")
        if not meta.get("sensitive") and not any(p.strip() for p in meta.get("pages", [])):
            unreadable[d["id"]] = PurePosixPath(d["path"].replace("\\", "/")).stem.upper()
    review_scans = {}
    checked = set()
    for slot in rows.values():
        source = slot["source"]
        inv = _q(source["subject_ref"]).upper()
        vendor = slot.get("vendor_code", "?").upper()
        mapped = aliases.get(vendor, set())
        vendor_id = next(iter(mapped)) if len(mapped) == 1 else vendor
        if (vendor_id, inv) in checked or vendor_id in indexed.get(inv, set()):
            continue
        checked.add((vendor_id, inv))
        # A named scan is a lead, never a verified match. Give the reviewer one
        # task to read it instead of a second task asserting the invoice is absent.
        token = re.compile(r"(?<![A-Z0-9-])" + re.escape(inv) + r"(?![A-Z0-9-])")
        candidates = [did for did, name in unreadable.items() if token.search(name)]
        if len(candidates) == 1:
            review_scans.setdefault(candidates[0], []).append((inv, vendor, source["doc_id"]))
            continue
        add_flag("MISSING_DOCUMENT", "medium", "supplier", vendor,
                 f"AP register lists invoice {inv} (vendor {vendor}, amount "
                 f"{slot.get('amount', '?')} {slot.get('currency', '')}, "
                 f"note: '{slot.get('note', '')}'). No indexed invoice matches this supplier and number.",
                 source["doc_id"], source["id"])
    return review_scans


def _check_attachment_refs(conn, inputs, add_flag):
    # Only an invoice deferring its origin declaration to an attachment counts as
    # an unfulfilled reference. Mentions elsewhere (e.g. an internal email
    # discussing the missing attachment) are hearsay, not the attachment itself.
    received = {e["source_claim_id"] for item in inputs.values() for e in item["evidence"]
                if e.get("source_claim_id") and not e.get("historical")}
    for c in conn.execute(
            "SELECT * FROM active_claims WHERE predicate = 'origin_attachment_ref'"):
        if c["id"] in received:
            continue
        ref = _q(c["value"]).upper()
        doc = conn.execute("SELECT path FROM docs WHERE id = ?", (c["doc_id"],)).fetchone()
        add_flag("MISSING_DOCUMENT", "medium", "input", c["subject_ref"] if c["subject_type"] == "input" else (doc["path"] if doc else "?"),
                 f"Attachment '{ref}' is referenced by {doc['path'] if doc else '?'} "
                 f"and has no linked supplier response.", c["doc_id"], c["id"])


def _check_marketing(conn, suppliers, inputs, product_line, add_flag):
    # ISO certification, supplier domicile and a material's origin answer
    # different questions. Only compare an assertion with the matching facts.
    assertions = {}
    for claim in conn.execute("SELECT * FROM active_claims WHERE predicate='marketing_claim' ORDER BY id"):
        assertions.setdefault(claim["value"], []).append(claim)
    for assertion, claims in assertions.items():
        claim = claims[0]
        differences = []
        docs = {c["doc_id"] for c in claims}
        for comp, data in inputs.items():
            if assertion == "all inputs sourced from Canadian suppliers":
                supplier = suppliers.get(data["vendor_code"], {})
                country = supplier.get("country")
                codes = {country} if country else set()
                if country and country != "CA":
                    docs.add(supplier.get("source_docs", {}).get("country"))
            elif assertion == "100% Canadian-made":
                origins = usable_origin_evidence(data["evidence"])
                codes = {e["country"] for e in origins}
                docs.update(e.get("doc_id") for e in origins if e["country"] != "CA")
            else:
                continue
            if codes - {"CA"}:
                differences.append(f"{comp} ({', '.join(sorted(codes - {'CA'}))})")
        if differences:
            add_flag("PUBLIC_CLAIM_CONFLICT", "medium", "product_line", product_line,
                     f"Review the claim '{assertion}' against these records: " + ", ".join(differences) + ".",
                     claim["doc_id"], claim["id"], docs)


def _check_currency(conn, inputs, cfg, add_flag):
    usd = [comp for comp, i in inputs.items() if (i.get("currency") or "").upper() == "USD"]
    if not usd:
        return
    docs = {inputs[comp]["currency_doc"] for comp in usd}
    rate, source = usd_cad_rate(conn, cfg.fx)
    if rate is None:
        add_flag("CURRENCY_GAP", "medium", "product_line", cfg.product_line,
                 f"Input(s) priced in USD ({', '.join(usd)}) but no FX rate on file "
                 f"anywhere in the vault. RVC cannot close without an auditable rate.", documents=docs)
    else:
        add_flag("CURRENCY_RATE_ON_FILE", "info", "product_line", cfg.product_line,
                 f"USD input(s) ({', '.join(usd)}) convert at "
                 f"{rate} CAD per USD from {source}.", documents=docs)


def _check_stale(conn, current_eff, cfg, add_flag):
    stale_docs = set()
    eff = _d(current_eff) or date.today()
    boundary = eff - timedelta(days=cfg.stale_days_threshold)
    rows = conn.execute(
        "SELECT c.doc_id, c.value AS d, d.path AS path FROM active_claims c"
        " JOIN docs d ON d.id = c.doc_id"
        " WHERE c.predicate = 'doc_date' AND d.duplicate_of IS NULL")
    for r in rows:
        dte = _d(r["d"])
        if dte and dte < boundary:
            stale_docs.add(r["doc_id"])
            add_flag("STALE_EVIDENCE", "info", "doc", r["path"],
                     f"{r['path']} is dated {r['d']}, before the current BOM effective "
                     f"period boundary {boundary.isoformat()}. Kept as history; must not "
                     f"silently feed current-period content calculations.",
                     r["doc_id"])
    return stale_docs


def _check_noise(conn, add_flag, unreadable_invoices):
    for d in conn.execute(
            "SELECT d.*, (SELECT COUNT(*) FROM claims WHERE doc_id = d.id) AS n"
            " FROM docs d WHERE d.duplicate_of IS NULL"):
        meta = json.loads(d["meta_json"] or "{}")
        if meta.get("sensitive"):
            add_flag("SENSITIVE_FILE", "info", "doc", d["path"],
                     f"Sensitive file quarantined - filename indicates personal data; "
                     f"its content was never read into the evidence store. Only this "
                     f"metadata record exists; the decision is in the audit log.",
                     d["id"])
            continue
        if meta.get("skipped") or meta.get("error") or (not any(str(page).strip() for page in meta.get("pages", []))):
            refs = unreadable_invoices.get(d["id"], [])
            message = f"No readable source text is available for {d['path']}. Review the original file."
            if refs:
                items = ", ".join(f"{number} ({vendor})" for number, vendor, _ in refs)
                message += f" Its filename matches an AP register entry: {items}. Check the invoice number and supplier on the scan."
            add_flag("UNREADABLE_DOCUMENT", "medium", "doc", d["path"],
                     message, d["id"], documents=(doc_id for _, _, doc_id in refs))
            continue
        if d["kind"] in ("manifest", "readme"):
            continue
        if meta.get("bom_import_issues"):
            for issue in meta["bom_import_issues"]:
                add_flag("BOM_MAPPING", "high", "doc", d["path"],
                         f"BOM table on page {issue['page']}, row {issue['header_row']}: {issue['en']}",
                         d["id"])
            continue
        if d["n"] == 0:
            add_flag("NO_TRADE_CONTENT", "info", "doc", d["path"],
                     f"{d['path']} yielded no trade-relevant claims - likely noise or "
                     f"internal chatter. Excluded from trade evidence.",
                     d["id"])


# ------------------------------------------------------------------ HS seeding

def _seed_hs(conn, rules, pl, inputs, kept_hs):
    pl_rules = rules.get("product_lines", {}).get(pl, {})
    seeds = dict(pl_rules.get("component_hs_seed", {}))
    fg = pl_rules.get("finished_good_hs_suggestion") or {}
    rows = [(pl, fg.get("hs_code", ""), fg.get("description", ""),
             fg.get("rationale", ""), "seed")]
    last_id = max([int(kv_get(conn, "last_hs_id", "0"))] + [r["id"] for r in kept_hs.values()])
    for comp, data in inputs.items():
        seed = seeds.get(comp) or {}
        rows.append((comp, seed.get("hs_code", ""), seed.get("description", ""),
                     "seed mapping - verify against current tariff schedule", "seed"))
        claim = data.get("hs_citation")
        if claim and claim["value"] != seed.get("hs_code") and re.fullmatch(r"\d{4}(?:\.\d{2}){1,3}", claim["value"]):
            rows.append((comp, claim["value"], data["description"],
                         f"Suggested on the current BOM, document {claim['doc_id']}, sheet {claim['page']}. "
                         "Review the source row and current tariff schedule.", "workbook"))
    for subject, code, desc, rationale, source in rows:
        if not code:
            continue
        kept = kept_hs.get((subject, code))
        if not kept:
            last_id += 1
        conn.execute(
            "INSERT INTO hs_suggestions (id, subject_ref, hs_code, description, rationale,"
            " source, status, created_at, reviewed_at, reviewed_by)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (kept["id"] if kept else last_id, subject, code, desc, rationale, source,
             kept["status"] if kept else "proposed", kept["created_at"] if kept else now(),
             kept["reviewed_at"] if kept else None, kept["reviewed_by"] if kept else None))
    kv_set(conn, "last_hs_id", str(last_id), commit=False)
