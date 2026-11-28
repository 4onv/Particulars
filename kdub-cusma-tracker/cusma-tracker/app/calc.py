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
from datetime import datetime, timezone

from .db import audit, now, kv_get


def _cost_rows(conn):
    rows = {}
    for c in conn.execute(
            "SELECT * FROM claims WHERE subject_type = 'costsheet' ORDER BY id"):
        slot = rows.setdefault(c["subject_ref"], {})
        if c["predicate"] in ("amount", "currency", "note"):
            slot[c["predicate"]] = c["value"]
    return rows


def _review_state(conn):
    out = {"proposed": 0, "approved": 0, "rejected": 0}
    for r in conn.execute("SELECT status, COUNT(*) AS n FROM claims GROUP BY status"):
        if r["status"] in out:
            out[r["status"]] = r["n"]
    return out


def run_calc(conn, cfg, rules, actor: str = "pipeline") -> dict:
    pl = cfg.product_line
    pl_rules = rules.get("product_lines", {}).get(pl, {})
    rvc_cfg = pl_rules.get("rule_of_origin", {})
    thresholds = rvc_cfg.get("rvc_thresholds", {}) or {}
    regional = set(rules.get("regional_countries", ["CA", "US", "MX"]))

    raw_rate = None
    try:
        stored = kv_get(conn, "fx_usd_cad")
        rate_source = "recorded decision"
        if stored is not None:
            raw_rate = float(stored)
        elif cfg.fx.get("USD_CAD") is not None:
            raw_rate = float(cfg.fx["USD_CAD"])
            rate_source = "config"
    except (TypeError, ValueError):
        raw_rate = None
    fx_resolved = raw_rate is not None
    assumed_preview = 1.0
    fx = raw_rate if fx_resolved else assumed_preview
    fx_basis = "resolved" if fx_resolved else "ASSUMED PREVIEW (1.00, not evidence)"

    inputs = {}
    for row in conn.execute("SELECT * FROM inputs WHERE product_line = ? ORDER BY id", (pl,)):
        evidence = json.loads(row["evidence_json"] or "[]")
        inputs[row["component_item"]] = {**dict(row), "evidence": evidence}

    comps = []
    total_materials_cad = 0.0
    usd_seen = False
    for comp, d in inputs.items():
        doc_ev = [e for e in d["evidence"] if e["type"] in ("origin", "mill") and e.get("country")]
        codes = sorted({e["country"] for e in doc_ev})
        docs_distinct = len({e["doc_id"] for e in doc_ev})
        any_approved = any(e.get("claims_status") == "approved" for e in doc_ev)
        status = d.get("status")

        if status == "conflict":
            all_regional = all(c in regional for c in codes)
            tier = 0 if all_regional else 2
            counts_floor = all_regional
        elif status in ("declared", "verified"):
            corroborated = docs_distinct >= 2 or any_approved
            tier = 0 if corroborated else 1
            counts_floor = corroborated
        else:
            tier = 2
            counts_floor = False

        value = float(d["ext_std_cost"] or 0)
        currency = (d.get("currency") or "CAD").upper()
        value_cad = value * fx if currency == "USD" else value
        if currency == "USD":
            usd_seen = True
        total_materials_cad += value_cad

        ca_certain = status in ("declared", "verified") and codes == ["CA"]
        ca_possible = ca_certain or (status == "conflict" and "CA" in codes) or status == "unknown"

        comps.append({
            "component": comp, "description": d.get("description", ""),
            "qty_per": d.get("qty_per"), "uom": d.get("uom"),
            "std_cost": d.get("std_cost"), "ext_std_cost": value,
            "currency": currency, "value_cad": round(value_cad, 2),
            "supplier_vendor_code": d.get("vendor_code"),
            "status": status, "origin": d.get("origin"), "codes": codes,
            "distinct_origin_docs": docs_distinct, "tier": tier,
            "counts_floor": counts_floor,
            "ca_certain": ca_certain, "ca_possible": ca_possible,
            "evidence_count": len(d["evidence"]),
        })

    cost = _cost_rows(conn)
    def _amt(name):
        try:
            return float((cost.get(name) or {}).get("amount") or 0)
        except ValueError:
            return 0.0

    tv = _amt("selling_price_per_unit")
    nc_cad = (_amt("direct_labour") + _amt("manufacturing_overhead")
              + _amt("inbound_freight") + _amt("direct_materials_cad_lines"))
    fastener_usd = _amt("fastener_kit")
    nc_total = nc_cad + fastener_usd * fx

    vnm_floor = sum(c["value_cad"] for c in comps if not c["counts_floor"])
    vnm_mid = sum(c["value_cad"] for c in comps if c["tier"] >= 2)
    vnm_ceiling = sum(c["value_cad"] for c in comps
                      if c["codes"] and all(x not in regional for x in c["codes"]))

    def _rvc(base, vnm):
        return round((base - vnm) / base * 100, 2) if base else None

    rvc = {
        "transaction_value": {
            "tv": tv, "threshold": thresholds.get("transaction_value"),
            "formula": "RVC_TV = (TV - VNM) / TV x 100",
            "floor": _rvc(tv, vnm_floor), "mid": _rvc(tv, vnm_mid),
            "ceiling": _rvc(tv, vnm_ceiling)},
        "net_cost": {
            "nc": round(nc_total, 2), "threshold": thresholds.get("net_cost"),
            "formula": "RVC_NC = (NC - VNM) / NC x 100",
            "floor": _rvc(nc_total, vnm_floor), "mid": _rvc(nc_total, vnm_mid),
            "ceiling": _rvc(nc_total, vnm_ceiling)},
    }

    ca_floor_val = sum(c["value_cad"] for c in comps if c["ca_certain"])
    ca_ceil_val = sum(c["value_cad"] for c in comps if c["ca_possible"])
    ca_content = {
        "floor": round(ca_floor_val / total_materials_cad * 100, 2) if total_materials_cad else None,
        "ceiling": round(ca_ceil_val / total_materials_cad * 100, 2) if total_materials_cad else None,
        "ca_floor_value": round(ca_floor_val, 2),
        "materials_total_cad": round(total_materials_cad, 2),
    }

    sensitivity = []
    for c in comps:
        entry = {"component": c["component"], "status": c["status"],
                 "rvc_floor_gain": None, "ca_gain": None}
        if not c["counts_floor"]:
            entry["rvc_floor_gain"] = round(
                (_rvc(tv, vnm_floor - c["value_cad"]) or 0) - (_rvc(tv, vnm_floor) or 0), 2)
        if not c["ca_certain"] and c["ca_possible"]:
            entry["ca_gain"] = round(c["value_cad"] / total_materials_cad * 100, 2)
        if entry["rvc_floor_gain"] or entry["ca_gain"]:
            sensitivity.append(entry)
    sensitivity.sort(key=lambda e: max(e["rvc_floor_gain"] or 0, e["ca_gain"] or 0),
                     reverse=True)

    unresolved = []
    if usd_seen and not fx_resolved:
        unresolved.append("FX rate for USD inputs not recorded - values are an "
                          "assumed 1.00 preview, not a result.")
    for c in comps:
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
        "fx": {"usd_cad": raw_rate if fx_resolved else None,
               "resolved": fx_resolved, "basis": fx_basis,
               "assumed_preview": None if fx_resolved else assumed_preview},
        "materials_total_cad": round(total_materials_cad, 2),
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
          {"fx_resolved": fx_resolved, "open_flags": len(open_flags)})
    conn.commit()
    return snapshot
