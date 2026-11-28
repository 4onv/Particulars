"""Deterministic RVC / Canadian-content calculation. Pure code over evidence.

The LLM never touches arithmetic. Uncertainty is resolved by showing BOUNDED
SCENARIOS, never by inventing a number:

- floor          : counts only corroborated/approved origin evidence. Single
                   uncorroborated declarations and unknowns count as
                   NON-originating. A conflict whose outcomes are all regional
                   counts as regional (the RVC math is identical either way) -
                   but it is still flagged for human resolution.
- mid (approved) : single-document declarations counts once approved.
- ceiling        : optimistic - all unknowns assumed regional.

FX: USD inputs are converted only with an explicitly recorded rate. With none
on file the snapshot is marked fx_required and values are shown as a labelled
illustrative preview at an assumed 1.00 - never as a result.

The output vocabulary is "supports / does not support" under a scenario -
the word 'qualified' is never used.
"""
from __future__ import annotations

import json
import re

from .db import audit, now, usd_cad_rate
from .reconcile import nonnegative_number, usable_origin_evidence


def _cost_rows(conn, product):
    products = {r[0].strip().upper() for r in conn.execute(
        "SELECT value FROM active_claims WHERE subject_type='bom_line' AND predicate='parent_item'"
        " UNION SELECT subject_ref FROM active_claims WHERE subject_type='product_cost'") if r[0]}
    allowed_docs = None
    if len(products | {product.upper()}) > 1:
        # Legacy sheets name the assembly in the document rather than on every row.
        # In a multi-assembly vault only a unique product reference scopes the whole sheet.
        tokens = re.compile(r"(?<![\w-])(?:" + "|".join(re.escape(p) for p in products) + r")(?![\w-])")
        allowed_docs = set()
        for doc in conn.execute("SELECT id, meta_json FROM docs WHERE id IN "
                                "(SELECT doc_id FROM active_claims WHERE subject_type='costsheet')"):
            content = "\n".join(json.loads(doc["meta_json"] or "{}").get("pages", []))
            if set(tokens.findall(content.upper())) == {product.upper()}:
                allowed_docs.add(doc["id"])
    citations = {}
    for c in conn.execute(
            "SELECT * FROM active_claims WHERE subject_type='costsheet' AND predicate IN ('amount','currency')"):
        if allowed_docs is not None and c["doc_id"] not in allowed_docs:
            continue
        # Keep amounts and currencies tied to the source row that supplied them.
        citation = (c["subject_ref"], c["doc_id"], c["page"], c["quote"])
        field = c["predicate"]
        value = nonnegative_number(c["value"]) if field == "amount" else (c["value"] or "").strip().upper()
        citations.setdefault(citation, {}).setdefault(field, set()).add(value)
    rows = {}
    for (item, *_), fields in citations.items():
        amount, currency = fields.get("amount", set()), fields.get("currency", set())
        entry = (next(iter(amount)), next(iter(currency))) if len(amount) == len(currency) == 1 else None
        rows.setdefault(item, set()).add(entry)
    return rows


def _review_state(conn):
    out = {"proposed": 0, "approved": 0, "rejected": 0}
    for r in conn.execute("SELECT status, COUNT(*) AS n FROM claims GROUP BY status"):
        if r["status"] in out:
            out[r["status"]] = r["n"]
    return out


def run_calc(conn, cfg, rules, actor: str = "pipeline", *, commit=True) -> dict:
    pl = cfg.product_line
    pl_rules = rules.get("product_lines", {}).get(pl, {})
    rvc_cfg = pl_rules.get("rule_of_origin", {})
    thresholds = rvc_cfg.get("rvc_thresholds", {}) or {}
    regional = set(rules.get("regional_countries", ["CA", "US", "MX"]))

    raw_rate, rate_source = usd_cad_rate(conn, cfg.fx)
    fx_resolved = raw_rate is not None
    assumed_preview = 1.0
    fx = raw_rate if fx_resolved else assumed_preview
    fx_basis = "resolved" if fx_resolved else "ASSUMED PREVIEW (1.00, not evidence)"
    cad_rates = {"CAD": 1.0, "USD": fx}

    def cad_value(amount, currency):
        value = nonnegative_number(amount)
        rate = cad_rates.get((currency or "").upper())
        return value * rate if value is not None and rate is not None else None

    inputs = {}
    for row in conn.execute("SELECT * FROM inputs WHERE product_line = ? ORDER BY id", (pl,)):
        evidence = json.loads(row["evidence_json"] or "[]")
        inputs[row["component_item"]] = {**dict(row), "evidence": evidence}

    comps = []
    unrounded_costs = {}
    usd_seen = False
    for comp, d in inputs.items():
        doc_ev = usable_origin_evidence(d["evidence"])
        codes = sorted({e["country"] for e in doc_ev})
        docs_distinct = len({e["doc_id"] for e in doc_ev})
        any_approved = any(e.get("claims_status") == "approved" for e in doc_ev)
        status = d.get("status")

        all_regional = bool(codes) and set(codes) <= regional
        if status == "conflict" and all_regional:
            tier = 0
        elif status in ("declared", "verified") and all_regional:
            corroborated = docs_distinct >= 2 or any_approved
            tier = 0 if corroborated else 1
        else:
            tier = 2
        counts_floor = tier == 0

        value = d["ext_std_cost"]
        currency = (d.get("currency") or "").upper()
        value_cad = cad_value(value, currency)
        if value_cad is not None:
            unrounded_costs[comp] = value_cad
        if currency == "USD":
            usd_seen = True

        ca_certain = counts_floor and codes == ["CA"]
        ca_possible = "CA" in codes or status == "unknown"

        comps.append({
            "component": comp, "description": d.get("description", ""),
            "qty_per": d.get("qty_per"), "uom": d.get("uom"),
            "std_cost": d.get("std_cost"), "ext_std_cost": value,
            "currency": currency, "value_cad": round(value_cad, 2) if value_cad is not None else None,
            "supplier_vendor_code": d.get("vendor_code"),
            "status": status, "origin": d.get("origin_country"), "codes": codes,
            "distinct_origin_docs": docs_distinct, "tier": tier,
            "counts_floor": counts_floor,
            "ca_certain": ca_certain, "ca_possible": ca_possible,
            "evidence_count": len(d["evidence"]),
        })

    cost = _cost_rows(conn, pl)
    def product_basis(field, fallback_items):
        nonlocal usd_seen
        rows = conn.execute(
            "SELECT c.value,c.id AS claim_id,c.doc_id,c.page,c.quote,d.path AS document"
            " FROM active_claims c JOIN docs d ON d.id=c.doc_id WHERE c.subject_type='product_cost'"
            " AND upper(trim(c.subject_ref))=upper(?) AND c.predicate=?", (pl, field)).fetchall()
        values = {nonnegative_number(c["value"]) for c in rows}
        if rows:
            return (values.pop() if len(values) == 1 else None), [dict(row) for row in rows]
        total = 0
        currencies = set()
        for name in fallback_items:
            candidates = cost.get(name, set())
            entry = next(iter(candidates)) if len(candidates) == 1 else None
            amount = cad_value(*entry) if entry else None
            if amount is None:
                return None, []
            total += amount
            currencies.add(entry[1])
        usd_seen |= "USD" in currencies
        return (total if fallback_items else None), []

    tv, price_rows = product_basis("selling_price_cad", ["selling_price_per_unit"])
    legacy_fields = ("direct_labour", "manufacturing_overhead", "inbound_freight",
                     "direct_materials_cad_lines", "fastener_kit")
    nc_total, net_cost_sources = product_basis("net_cost_cad", pl_rules.get("net_cost_items", legacy_fields))
    priced = [c for c in comps if c["value_cad"] is not None]
    complete_costs = bool(comps) and len(priced) == len(comps)
    # A converted BOM line can be worth less than one cent per finished unit.
    # Aggregate the source precision, then round the displayed currency and percentage.
    total_materials_cad = sum(unrounded_costs.values()) if complete_costs else None
    vnm_floor = sum(unrounded_costs[c["component"]] for c in priced if not c["counts_floor"])
    vnm_mid = sum(unrounded_costs[c["component"]] for c in priced if c["tier"] >= 2)
    vnm_ceiling = sum(unrounded_costs[c["component"]] for c in priced
                      if c["codes"] and all(x not in regional for x in c["codes"]))

    def _rvc(base, vnm):
        return round((base - vnm) / base * 100, 2) if base and complete_costs else None

    rvc = {
        "transaction_value": {
            "tv": tv, "threshold": thresholds.get("transaction_value"),
            "formula": "RVC_TV = (TV - VNM) / TV x 100",
            "price_sources": price_rows,
            "floor": _rvc(tv, vnm_floor), "mid": _rvc(tv, vnm_mid),
            "ceiling": _rvc(tv, vnm_ceiling)},
        "net_cost": {
            "nc": round(nc_total, 2) if nc_total is not None else None, "threshold": thresholds.get("net_cost"),
            "net_cost_sources": net_cost_sources,
            "formula": "RVC_NC = (NC - VNM) / NC x 100",
            "floor": _rvc(nc_total, vnm_floor), "mid": _rvc(nc_total, vnm_mid),
            "ceiling": _rvc(nc_total, vnm_ceiling)},
    }

    ca_floor_val = sum(unrounded_costs[c["component"]] for c in priced if c["ca_certain"])
    ca_ceil_val = sum(unrounded_costs[c["component"]] for c in priced if c["ca_possible"])
    material_total_display = round(total_materials_cad, 2) if complete_costs else None
    ca_content = {
        "floor": round(ca_floor_val / total_materials_cad * 100, 2) if total_materials_cad else None,
        "ceiling": round(ca_ceil_val / total_materials_cad * 100, 2) if total_materials_cad else None,
        "ca_floor_value": round(ca_floor_val, 2) if complete_costs else None,
        "materials_total_cad": material_total_display,
    }

    sensitivity = []
    for c in priced:
        entry = {"component": c["component"], "status": c["status"],
                 "rvc_floor_gain": None, "ca_gain": None}
        if complete_costs and tv and not c["counts_floor"] and (not c["codes"] or regional.intersection(c["codes"])):
            entry["rvc_floor_gain"] = round(_rvc(tv, vnm_floor - unrounded_costs[c["component"]]) - _rvc(tv, vnm_floor), 2)
        if total_materials_cad and not c["ca_certain"] and c["ca_possible"]:
            entry["ca_gain"] = round(unrounded_costs[c["component"]] / total_materials_cad * 100, 2)
        if entry["rvc_floor_gain"] or entry["ca_gain"]:
            sensitivity.append(entry)
    sensitivity.sort(key=lambda e: max(e["rvc_floor_gain"] or 0, e["ca_gain"] or 0),
                     reverse=True)

    unresolved = []
    if tv is None and (price_rows or len(cost.get("selling_price_per_unit", ())) > 1):
        unresolved.append("Review the product's conflicting selling-price records.")
    if nc_total is None:
        unresolved.append("Net-cost basis has not been established for this assembly.")
    if not usd_seen and not fx_resolved and complete_costs:
        fx_basis = "CAD amounts from source records"
    if usd_seen and not fx_resolved:
        unresolved.append("USD amounts use a preview FX rate of 1.00 until a reviewer records the exchange rate.")
    for c in comps:
        if c["value_cad"] is None:
            unresolved.append(f"Cost or currency evidence needed for {c['component']}.")
        if c["status"] == "unknown":
            unresolved.append(f"Origin unknown: {c['component']}")
        elif c["status"] == "conflict":
            unresolved.append(f"Origin conflict: {c['component']} ({c['codes']})")

    open_flags = [dict(r) for r in conn.execute(
        "SELECT kind, severity, message FROM flags WHERE status = 'open'")]

    snapshot = {
        "product_line": pl,
        "generated_at": now(),
        "disclaimer": ("Illustrative scaffolding only. No origin, classification or "
                       "legal determination is made. A person confirms every rule "
                       "reference and classification."),
        "fx": {"usd_cad": raw_rate, "source": rate_source,
               "resolved": fx_resolved, "basis": fx_basis,
               "assumed_preview": assumed_preview if usd_seen and not fx_resolved else None},
        "materials_total_cad": material_total_display,
        "vnm_cad": {case: round(amount, 2) if complete_costs else None
                    for case, amount in (("floor", vnm_floor), ("mid", vnm_mid), ("ceiling", vnm_ceiling))},
        "inputs": comps,
        "rvc": rvc,
        "canadian_content": ca_content,
        "sensitivity": sensitivity,
        "review_state": _review_state(conn),
        "unresolved": unresolved,
        "open_flags": len(open_flags),
        "phrasing_note": "supports/does not support only - never 'qualified'.",
    }

    conn.execute(
        "INSERT INTO rvc_runs (created_at, fx_usd_cad, fx_source, snapshot_json)"
        " VALUES (?, ?, ?, ?)",
        (now(), raw_rate, fx_basis, json.dumps(snapshot, ensure_ascii=False)))
    audit(conn, actor, "calc", "product_line", pl, None,
          {"fx_resolved": fx_resolved, "open_flags": len(open_flags)}, commit=False)
    if commit:
        conn.commit()
    return snapshot
