"""Evidence dossier export: JSON + CSV, every field traceable to source docs.

The dossier is what a person hands a buyer/auditor after review is complete.
Export includes the review state so an unfinished export is visibly
unfinished - trust is a property of the process, not a checkbox.
"""
from __future__ import annotations

import csv
import hashlib
import json
from pathlib import Path
from uuid import uuid4

from . import APP_NAME, DISCLAIMER
from .db import flag_review_history, now


def flag_inventory(conn):
    """Scope a review to a finding and its source, even across reimports with different row IDs."""
    result = []
    for row in conn.execute(
            "SELECT f.id, f.status, f.subject_ref, f.kind, f.message, f.severity, d.sha256 FROM flags f"
            " LEFT JOIN docs d ON d.id=f.evidence_doc_id ORDER BY f.id"):
        identity = json.dumps([row["kind"], row["subject_ref"], row["message"], row["sha256"]],
                              ensure_ascii=False, separators=(",", ":"))
        key = hashlib.sha256(identity.encode()).hexdigest()[:24]
        result.append((row["id"], key, row["status"], row["subject_ref"], row["severity"], row["kind"]))
    return result


def build_dossier(conn, rules) -> dict:
    review = {"proposed": 0, "approved": 0, "rejected": 0}
    for r in conn.execute("SELECT status, COUNT(*) AS n FROM claims GROUP BY status"):
        if r["status"] in review:
            review[r["status"]] = r["n"]

    latest_run = conn.execute(
        "SELECT snapshot_json FROM rvc_runs ORDER BY id DESC LIMIT 1").fetchone()
    snapshot = json.loads(latest_run["snapshot_json"]) if latest_run else None
    product_line = (snapshot or {}).get("product_line")

    inputs = []
    for row in conn.execute("SELECT * FROM inputs ORDER BY id"):
        evidence = json.loads(row["evidence_json"] or "[]")
        current_sources = {e["doc_id"] for e in evidence if e.get("source_claim_id") and not e.get("historical")}
        replies = []
        for reply in conn.execute(
                "SELECT r.doc_id, r.title, ref.value AS attachment, src.path AS invoice_document,"
                " ref.quote AS invoice_quote, d.ingested_at AS received_at, d.meta_json, r.claim_id,"
                " c.status AS review_status, c.quote, c.value AS country, c.reviewed_at, c.reviewed_by"
                " FROM supplier_responses r JOIN docs d ON d.id=r.doc_id JOIN claims ref ON ref.id=r.source_claim_id"
                " JOIN docs src ON src.id=ref.doc_id LEFT JOIN claims c ON c.id=r.claim_id"
                " WHERE r.component=? AND r.product_line=? ORDER BY r.doc_id", (row["component_item"], row["product_line"])):
            item = dict(reply)
            item["text"] = json.loads(item.pop("meta_json"))["pages"][0]
            item["current"] = item["doc_id"] in current_sources
            replies.append(item)
        flags = [dict(r) for r in conn.execute(
            "SELECT kind, severity, message FROM flags WHERE subject_ref = ? AND status = 'open'",
            (row["component_item"],))]
        hs = [dict(r) for r in conn.execute(
            "SELECT hs_code, description, status FROM hs_suggestions WHERE subject_ref = ?",
            (row["component_item"],))]
        inputs.append({
            "component": row["component_item"],
            "description": row["description"],
            "qty_per": row["qty_per"], "uom": row["uom"],
            "std_cost": row["std_cost"], "ext_std_cost": row["ext_std_cost"],
            "currency": row["currency"],
            "supplier_vendor_code": row["vendor_code"],
            "origin_status": row["status"], "origin_country": row["origin_country"],
            "revision": row["revision"], "effective_date": row["eff_date"],
            "evidence": [
                {"type": e.get("type"), "country": e.get("country"),
                 "raw": e.get("raw"), "document": e.get("path"),
                 "page": e.get("page"), "quote": e.get("quote"),
                 "claim_id": e.get("claim_id"), "claim_status": e.get("claims_status"),
                 "language": e.get("language"), "confidence": e.get("confidence"),
                 "historical": bool(e.get("historical")), "needs_item_match": bool(e.get("pending_check"))}
                for e in evidence if e.get("type") != "domicile"],
            "hs_suggestions": hs,
            "open_flags": flags,
            "supplier_responses": replies,
        })

    flags = [dict(r) for r in conn.execute(
        "SELECT f.id, f.kind, f.severity, f.subject_ref, f.message, f.status, d.sha256 AS source_sha256"
        " FROM flags f LEFT JOIN docs d ON d.id=f.evidence_doc_id ORDER BY f.severity, f.id")]
    histories = flag_review_history(conn)
    for flag in flags:
        history = histories.get(flag["id"], [])
        flag["review_history"] = history
        if history:
            flag["reviewed_at"] = history[-1]["reviewed_at"]

    return {
        "app": APP_NAME,
        "generated_at": now(),
        "disclaimer": DISCLAIMER,
        "product_line": product_line,
        "product_hs_suggestions": [dict(r) for r in conn.execute(
            "SELECT hs_code, description, rationale, status, reviewed_at, reviewed_by"
            " FROM hs_suggestions WHERE subject_ref=?", (product_line,))],
        "review_state": review,
        "review_queue": {
            "needs_review": sum(f["status"] == "open" and f["severity"] != "info" for f in flags),
            "file_notes": sum(f["status"] == "open" and f["severity"] == "info" for f in flags),
            "all_findings": len(flags),
        },
        "inputs": inputs,
        "flags": flags,
        "rvc_snapshot": snapshot,
    }


def export_dossier(conn, rules, out_dir: str | Path = "data/exports") -> dict:
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    dossier = build_dossier(conn, rules)
    stamp = dossier["generated_at"].replace(":", "").replace("-", "") + "_" + uuid4().hex[:10]
    jpath = out_dir / f"dossier_{stamp}.json"
    cpath = out_dir / f"dossier_{stamp}.csv"

    jpath.write_text(json.dumps(dossier, indent=2, ensure_ascii=False), encoding="utf-8")

    with cpath.open("w", newline="", encoding="utf-8") as f:
        write_dossier_csv(dossier, f)

    return {"json": str(jpath), "csv": str(cpath)}


def write_dossier_csv(dossier, f):
    w = csv.writer(f)
    w.writerow(["component", "description", "qty_per", "uom", "std_cost",
                "ext_std_cost", "currency", "supplier", "origin_status",
                "origin_country", "rev", "eff_date", "evidence_docs",
                "evidence_countries", "open_flags", "hs_pending", "hs_confirmed",
                "supplier_response", "supplier_response_review"])
    for i in dossier["inputs"]:
        ev_docs = "; ".join(sorted({e["document"] or "?" for e in i["evidence"]
                                     if e.get("document")})) or "NONE"
        ev_countries = "; ".join(sorted({e["country"] for e in i["evidence"]
                                         if e.get("country")})) or "unknown"
        fl = "; ".join(f["kind"] for f in i["open_flags"]) or "none"
        hs_p = "; ".join(h["hs_code"] for h in i["hs_suggestions"]
                         if h["status"] == "proposed") or "none"
        hs_c = "; ".join(h["hs_code"] for h in i["hs_suggestions"]
                         if h["status"] == "confirmed") or "none"
        reply = next((r for r in i.get("supplier_responses", []) if r["current"]), None)
        w.writerow([i["component"], i["description"], i["qty_per"], i["uom"],
                    i["std_cost"], i["ext_std_cost"], i["currency"],
                    i["supplier_vendor_code"], i["origin_status"],
                    i["origin_country"], i["revision"], i["effective_date"],
                    ev_docs, ev_countries, fl, hs_p, hs_c,
                    "Supplier reply: " + reply["title"] if reply else "",
                    (reply["review_status"] or "awaiting review") if reply else ""])
