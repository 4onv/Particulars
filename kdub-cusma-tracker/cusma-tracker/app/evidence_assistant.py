"""Prepare a read-only, material-scoped record for the browser evidence assistant."""
from .reconcile import ocr_review_needed, usable_origin_evidence


def assistant_context(row, evidence, request=None):
    # The assistant and the calculation must agree about rejected, obsolete and
    # ambiguous sources. A vendor address or draft is never proof of origin.
    usable = {id(source) for source in usable_origin_evidence(evidence)}
    sources = []
    seen = set()
    for source in evidence:
        doc_id = source.get("doc_id")
        claim_id = source.get("claim_id")
        if not doc_id:
            continue
        key = f"{doc_id}-{claim_id or 'document'}"
        if key in seen:
            continue
        seen.add(key)
        sources.append({
            "id": key, "doc_id": doc_id, "claim_id": claim_id,
            "name": (source.get("path") or "").replace("\\", "/").rsplit("/", 1)[-1],
            "page": source.get("page") or 1, "quote": source.get("quote") or "",
            "reading": source.get("reading") or {}, "language": source.get("language") or "und",
            "kind": source["type"], "country": source.get("country"),
            "usable": id(source) in usable, "approved": source.get("claims_status") == "approved",
            "ocrPending": ocr_review_needed(source),
            "historical": bool(source.get("historical")), "ambiguous": bool(source.get("pending_check")),
            "rejected": source.get("claims_status") == "rejected",
        })
    request = request or {}
    reply = request.get("response") or {}
    return {
        "component": row["component_item"], "status": row["status"] or "unknown",
        "country": row["origin_country"], "sources": sources,
        "stage": request.get("stage"), "attachment": request.get("attachment"),
        "invoice": request.get("invoice"), "requestClaim": request.get("source_claim_id"),
        "replyDoc": reply.get("doc_id"),
    }
