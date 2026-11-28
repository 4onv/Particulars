"""Extraction orchestration: docs -> proposed claims.

Golden rules enforced here:
- Sensitive docs are never extracted (double check after ingest quarantine).
- Duplicates and manifests/readmes produce no claims (they are bookkeeping).
- Every claim keeps its (doc, page, quote) chain of custody.
"""
from __future__ import annotations

import json

from .db import audit, now
from .llm import MockLLM, invoice_number_claims, make_client
from .bom_tables import inspect_bom_tables, validate_columns
from .supplier_tables import item_claims


def _store_claim(conn, c):
    conn.execute(
        "INSERT INTO claims (doc_id, page, quote, subject_type, subject_ref, predicate,"
        " value, value_type, language, confidence, status, note, created_at)"
        " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'proposed', ?, ?)",
        (c["doc_id"], c.get("page", 1), c.get("quote", ""), c["subject_type"], c["subject_ref"],
         c["predicate"], c.get("value", ""), c.get("value_type", "text"), c.get("language", "en"),
         c.get("confidence", "medium"), c.get("note", ""), now()))


def _sync_table_claims(conn, doc, managed, claims):
    """Keep reviewed IDs stable. Retire obsolete associations without removing their history."""
    def identity(c):
        return (c["page"], c["quote"], c["subject_ref"], c["predicate"], c["value"], c["note"])

    existing = {identity(c): c for c in conn.execute(
        "SELECT * FROM claims WHERE doc_id=? AND subject_type IN ('bom_line','superseded_bom_line')",
        (doc["id"],)) if c["page"] in managed}
    wanted = {identity(c): c for c in claims}
    additions = 0
    for key, old in existing.items():
        kind = "bom_line" if key in wanted else "superseded_bom_line"
        if old["subject_type"] != kind:
            conn.execute("UPDATE claims SET subject_type=? WHERE id=?", (kind, old["id"]))
            audit(conn, "pipeline", "bom_mapping:association", "claim", old["id"],
                  {"subject_type": old["subject_type"]}, {"subject_type": kind}, commit=False)
    for key, c in wanted.items():
        if key not in existing:
            _store_claim(conn, c)
            additions += 1
    return additions


def _flag_once(conn, kind, severity, subject_ref, message, doc_id=None):
    row = conn.execute(
        "SELECT id FROM flags WHERE kind = ? AND subject_ref = ?",
        (kind, str(subject_ref))).fetchone()
    if row:
        return row["id"]
    cur = conn.execute(
        "INSERT INTO flags (kind, severity, subject_type, subject_ref, message,"
        " evidence_doc_id, status, created_at) VALUES (?, ?, ?, ?, ?, ?, 'open', ?)",
        (kind, severity, "doc", str(subject_ref), message, doc_id, now()))
    return cur.lastrowid


def extract_all(conn, cfg, client=None, actor: str = "pipeline", force: bool = False, *, progress=None) -> dict:
    validate_columns(cfg.bom_columns)
    client = client or make_client(cfg.llm, conn=conn)
    # Earlier AI imports kept missing quotations as active proposals. Preserve the
    # record and every human decision, but retire the explicitly ungrounded proposals.
    for (claim_id,) in conn.execute(
            "SELECT id FROM claims WHERE status='proposed' AND reviewed_by IS NULL"
            " AND note='model quote not located verbatim - low confidence'").fetchall():
        conn.execute("UPDATE claims SET status='rejected',reviewed_by='source-validation',reviewed_at=? WHERE id=?",
                     (now(), claim_id))
        audit(conn, "source-validation", "retire_unlocated_quote", "claim", claim_id,
              {"status": "proposed"}, {"status": "rejected"}, commit=False)
    stats = {"extracted_docs": 0, "claims": 0, "skipped_sensitive": 0,
             "skipped_other": 0}
    docs = conn.execute(
        "SELECT * FROM docs WHERE duplicate_of IS NULL ORDER BY id").fetchall()
    for index, doc in enumerate(docs, 1):
        if progress:
            progress("extract", index, len(docs))
        meta = json.loads(doc["meta_json"] or "{}")
        if meta.get("sensitive"):
            # flag ownership lives in reconcile (_check_noise) so it survives rebuilds
            stats["skipped_sensitive"] += 1
            continue
        if doc["kind"] in ("manifest", "readme", "supplier_response"):
            stats["skipped_other"] += 1
            continue
        if meta.get("skipped"):
            stats["skipped_other"] += 1
            continue
        existing = conn.execute(
            "SELECT COUNT(*) AS n FROM claims WHERE doc_id = ?", (doc["id"],)).fetchone()["n"]
        pages = meta.get("pages") or []
        if not pages:
            if not meta.get("error"):
                _flag_once(conn, "UNREADABLE_DOCUMENT", "low", doc["path"],
                           f"No extractable text: {doc['path']}", doc["id"])
            stats["skipped_other"] += 1
            continue

        # Backfill existing indexed pages without invalidating any human review IDs.
        if doc["kind"] in ("pdf", "img", "txt", "docx") and meta.get("supplier_tables_version") != 2:
            if not meta.get("supplier_tables_version"):
                for claim in item_claims(doc, pages):
                    _store_claim(conn, claim)
                    stats["claims"] += 1
            if existing and not force:
                known = {(row["value"] or "").casefold() for row in conn.execute(
                    "SELECT value FROM claims WHERE doc_id=? AND predicate='invoice_no'", (doc["id"],))}
                hints = meta.get("hints", {})
                confidence = "low" if hints.get("scan") or hints.get("ocr") else "medium"
                for claim in invoice_number_claims(doc["id"], pages, confidence):
                    if claim["value"].casefold() not in known:
                        _store_claim(conn, claim)
                        known.add(claim["value"].casefold())
                        stats["claims"] += 1
            meta["supplier_tables_version"] = 2
            conn.execute("UPDATE docs SET meta_json=? WHERE id=?",
                         (json.dumps(meta, ensure_ascii=False), doc["id"]))

        managed = set()
        mapped_count = 0
        if doc["kind"] in ("csv", "xlsx"):
            profile = {"version": 1, "columns": cfg.bom_columns}
            if existing and not force and meta.get("bom_profile") == profile:
                stats["skipped_other"] += 1
                continue
            tables = inspect_bom_tables(doc, pages, cfg.bom_columns)
            managed = {t["page"] for t in tables if not t["legacy"]}
            prior = set(meta.get("bom_mapped_pages", []))
            if managed or prior:
                desired = [claim for table in tables for claim in table["claims"]]
                restored = prior & {t["page"] for t in tables if t["legacy"]}
                if restored:
                    desired.extend(c for c in MockLLM().extract(dict(doc), pages)
                                   if c["subject_type"] == "bom_line" and c["page"] in restored)
                mapped_count = _sync_table_claims(conn, doc, managed | prior, desired)
            meta.update(bom_profile=profile, bom_mapped_pages=sorted(managed),
                        bom_table_pages=sorted({t["page"] for t in tables}),
                        bom_import_issues=[
                            {"page": t["page"], "header_row": t["header_row"], "en": en, "fr": fr}
                            for t in tables for en, fr in zip(t["issues"], t["issues_fr"])])
            conn.execute("UPDATE docs SET meta_json=? WHERE id=?", (json.dumps(meta, ensure_ascii=False), doc["id"]))

        if existing and not force:
            stats["claims"] += mapped_count
            stats["skipped_other"] += 1
            continue
        # Rows already processed by a deterministic mapping stay out of any optional
        # model extraction. Blank placeholders preserve original page coordinates.
        remaining = ["" if i in managed else text for i, text in enumerate(pages, 1)]
        claims = client.extract(dict(doc), remaining) if any(remaining) else []
        for c in claims:
            _store_claim(conn, c)
        stats["extracted_docs"] += 1
        stats["claims"] += len(claims) + mapped_count
        audit(conn, actor, "extract_doc", "doc", str(doc["id"]),
              None, {"claims": len(claims) + mapped_count, "provider": getattr(client, "name", "?")})
    conn.commit()
    return stats
