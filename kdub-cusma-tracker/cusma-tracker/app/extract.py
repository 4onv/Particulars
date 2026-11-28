"""Extraction orchestration: docs -> proposed claims.

Golden rules enforced here:
- Sensitive docs are never extracted (double check after ingest quarantine).
- Duplicates and manifests/readmes produce no claims (they are bookkeeping).
- Every claim keeps its (doc, page, quote) chain of custody.
"""
from __future__ import annotations

import json

from .db import audit, now
from .llm import make_client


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


def extract_all(conn, cfg, client=None, actor: str = "pipeline", force: bool = False) -> dict:
    client = client or make_client(cfg.llm, conn=conn)
    stats = {"extracted_docs": 0, "claims": 0, "skipped_sensitive": 0,
             "skipped_other": 0}
    docs = conn.execute(
        "SELECT * FROM docs WHERE duplicate_of IS NULL ORDER BY id").fetchall()
    for doc in docs:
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
        if existing and not force:
            stats["skipped_other"] += 1
            continue

        pages = meta.get("pages") or []
        if not pages:
            if not meta.get("error"):
                _flag_once(conn, "UNREADABLE_DOCUMENT", "low", doc["path"],
                           f"No extractable text: {doc['path']}", doc["id"])
            stats["skipped_other"] += 1
            continue

        claims = client.extract(dict(doc), pages)
        for c in claims:
            conn.execute(
                "INSERT INTO claims (doc_id, page, quote, subject_type, subject_ref, predicate,"
                " value, value_type, language, confidence, status, note, created_at)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'proposed', ?, ?)",
                (c["doc_id"], c.get("page", 1), c.get("quote", ""),
                 c["subject_type"], c["subject_ref"], c["predicate"], c.get("value", ""),
                 c.get("value_type", "text"), c.get("language", "en"),
                 c.get("confidence", "medium"), c.get("note", ""), now()))
        stats["extracted_docs"] += 1
        stats["claims"] += len(claims)
        audit(conn, actor, "extract_doc", "doc", str(doc["id"]),
              None, {"claims": len(claims), "provider": getattr(client, "name", "?")})
    conn.commit()
    return stats
