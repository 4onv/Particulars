"""Trace a missing invoice attachment through receipt and human verification."""
import hashlib
import json
import re
from collections import Counter
from datetime import date

from .countries import COUNTRY_CODES
from .db import audit, now


class RequestError(ValueError):
    def __init__(self, message, status=422):
        super().__init__(message)
        self.status = status


def evidence_request(conn, product_line, component=None):
    return next(_evidence_requests(conn, product_line, {component} if component is not None else None), None)


def _evidence_requests(conn, product_line, components):
    """Only draft from a current invoice reference attributable to one material."""
    candidates = []
    for row in conn.execute(
            "SELECT i.*, s.name AS supplier FROM inputs i JOIN suppliers s ON s.id=i.supplier_id"
            " WHERE i.product_line=? AND i.evidence_json LIKE '%attachment_ref%' ORDER BY i.id",
            (product_line,)):
        evidence = [item for item in json.loads(row["evidence_json"])
                    if not item.get("historical") and item["claims_status"] != "rejected"]
        for ref in evidence:
            if ref["type"] != "attachment_ref" or ref.get("pending_check"):
                continue
            invoices = {item["raw"] for item in evidence if item["doc_id"] == ref["doc_id"]
                        and item["type"] == "invoice_no"}
            if len(invoices) == 1:
                candidates.append((row, ref, invoices.pop()))
    claim_counts = Counter(ref["claim_id"] for _, ref, _ in candidates)
    material_counts = Counter(row["component_item"] for row, _, _ in candidates)
    for row, ref, invoice in candidates:
        item = row["component_item"]
        if components is not None and item not in components:
            continue
        if claim_counts[ref["claim_id"]] != 1 or material_counts[item] != 1:
            continue
        reply = conn.execute(
            "SELECT r.*, d.meta_json, c.status, c.quote, c.value AS country FROM supplier_responses r"
            " JOIN docs d ON d.id=r.doc_id LEFT JOIN claims c ON c.id=r.claim_id"
            " WHERE r.product_line=? AND r.component=? AND r.source_claim_id=? ORDER BY r.doc_id DESC LIMIT 1",
            (product_line, item, ref["claim_id"])).fetchone()
        response = None
        stage = "draft"
        if reply:
            response = {key: reply[key] for key in ("doc_id", "title", "claim_id", "quote", "country")}
            response["text"] = json.loads(reply["meta_json"])["pages"][0]
            stage = "verified" if reply["status"] == "approved" else "received"
        attachment, supplier = ref["raw"], row["supplier"]
        followup = conn.execute(
            "SELECT sent_on, follow_up_on FROM supplier_followups WHERE product_line=? AND component=? AND source_claim_id=?",
            (product_line, item, ref["claim_id"])).fetchone()
        yield {
            "component": item, "description": row["description"], "supplier": supplier, "invoice": invoice,
            "attachment": attachment, "source_claim_id": ref["claim_id"], "source_doc_id": ref["doc_id"],
            "source_quote": ref["quote"], "stage": stage, "response": response,
            "followup": dict(followup) if followup else None,
            "subject": f"Attachment {attachment} for invoice {invoice} · {item}",
            "subject_fr": f"Pièce jointe {attachment} pour la facture {invoice} · {item}",
            "subject_es": f"Documento adjunto {attachment} de la factura {invoice} · {item}",
            "body_es": (f"Hola, {supplier}:\n\nEn su factura {invoice} se menciona el documento adjunto "
                        f"{attachment} como respaldo del país de origen de la pieza {item}. "
                        f"¿Podrían enviarnos la declaración y confirmar qué país indica como origen "
                        f"de esta pieza? Por favor, incluyan los números de factura y de pieza "
                        f"en su respuesta.\n\nGracias."),
            "body_fr": (f"Bonjour,\n\nVotre facture {invoice} renvoie à la pièce jointe {attachment} "
                        f"pour préciser le pays d’origine de l’article {item}. Pourriez-vous nous "
                        f"transmettre la déclaration et nous confirmer le pays d’origine qu’elle indique "
                        f"pour cet article ? Veuillez inclure les numéros de facture et d’article "
                        f"dans votre réponse.\n\nMerci."),
            "body": (f"Hello {supplier},\n\nYour invoice {invoice} refers to Attachment {attachment} "
                     f"for the country of origin of {item} ({row['description']}). "
                     f"Could you send us the declaration and confirm which country it identifies "
                     f"as the origin of this part? Please include the invoice and part numbers "
                     f"with your reply.\n\nThank you."),
        }


def waiting_for_supplier(conn, product_line):
    """Only remind on the same current invoice reference and before receipt."""
    components = {row["component"] for row in conn.execute(
        "SELECT DISTINCT component FROM supplier_followups WHERE product_line=? AND follow_up_on IS NOT NULL",
        (product_line,))}
    if not components:
        return []
    waiting = [item for item in _evidence_requests(conn, product_line, components)
               if item["stage"] == "draft" and item["followup"] and item["followup"]["follow_up_on"]]
    return sorted(waiting, key=lambda item: (item["followup"]["follow_up_on"], item["supplier"], item["component"]))


def record_followup(conn, product_line, request, sent_on, follow_up_on, action):
    if request["stage"] != "draft":
        raise RequestError("A reply is already on file for this request.", 409)
    previous = request["followup"]
    if action == "close" and not previous:
        return
    sent_on = previous["sent_on"] if previous else sent_on
    if action == "close":
        follow_up_on = None
    elif action == "save":
        try:
            sent = date.fromisoformat(sent_on)
            due = date.fromisoformat(follow_up_on)
            if sent.isoformat() != sent_on or due.isoformat() != follow_up_on or due < sent:
                raise ValueError
        except ValueError:
            raise RequestError("Choose a follow-up date on or after the date sent.")
    else:
        raise RequestError("Unknown follow-up action.")
    record = {"sent_on": sent_on, "follow_up_on": follow_up_on}
    if previous == record:
        return
    key = (product_line, request["component"], request["source_claim_id"])
    conn.execute("INSERT INTO supplier_followups(product_line, component, source_claim_id, sent_on, follow_up_on)"
                 " VALUES(?,?,?,?,?) ON CONFLICT(product_line, component, source_claim_id) DO UPDATE"
                 " SET follow_up_on=excluded.follow_up_on", (*key, sent_on, follow_up_on))
    audit(conn, "web-ui", "evidence:followup", "claim", request["source_claim_id"],
          before=previous, after=record, commit=False)


def receive_response(conn, product_line, request, title, text, previous_doc_id=None):
    title = title.strip()
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    if not title or len(title) > 160 or re.search(r"[\x00-\x1f/\\]", title):
        raise RequestError("Give the reply a title of up to 160 characters without slashes or line breaks.")
    if not text.strip() or len(text) > 32000 or "\x00" in text:
        raise RequestError("Paste the supplier’s reply as plain text, up to 32,000 characters.")
    previous = request["response"]
    if previous:
        if title == previous["title"] and text == previous["text"]:
            return False
        if request["stage"] == "verified" or previous_doc_id != previous["doc_id"]:
            raise RequestError("This request already has a reply. Review the saved source before replacing it.", 409)
        if previous["claim_id"]:
            # An explicit replacement retires its origin estimate, preserving the original source.
            conn.execute("UPDATE claims SET status='rejected', reviewed_at=?, reviewed_by='web-ui' WHERE id=?",
                         (now(), previous["claim_id"]))
            audit(conn, "web-ui", "claim:replaced", "claim", previous["claim_id"],
                  after={"status": "rejected"}, commit=False)
    raw = text.encode("utf-8")
    doc = conn.execute(
        "INSERT INTO docs(path, sha256, kind, language, pages, size_bytes, ingested_at, meta_json)"
        " VALUES(?, ?, 'supplier_response', 'und', 1, ?, ?, ?)",
        (f"Supplier responses/{request['component']}/{title}", hashlib.sha256(raw).hexdigest(),
         len(raw), now(), json.dumps({"pages": [text]}, ensure_ascii=False))).lastrowid
    conn.execute("INSERT INTO supplier_responses(doc_id, product_line, component, source_claim_id, title)"
                 " VALUES(?, ?, ?, ?, ?)", (doc, product_line, request["component"], request["source_claim_id"], title))
    conn.execute("UPDATE supplier_followups SET follow_up_on=NULL WHERE product_line=? AND component=? AND source_claim_id=?",
                 (product_line, request["component"], request["source_claim_id"]))
    audit(conn, "web-ui", "evidence:received", "doc", doc,
          after={"invoice": request["invoice"], "component": request["component"],
                 "source_claim_id": request["source_claim_id"]}, commit=False)
    return True


def verify_response(conn, request, doc_id, country, quote):
    reply = request["response"]
    if reply is None or reply["doc_id"] != doc_id:
        raise RequestError("The source has changed. Review the current supplier reply.", 409)
    country = country.strip().upper()
    quote = quote.replace("\r\n", "\n").replace("\r", "\n").strip()
    if country not in COUNTRY_CODES:
        raise RequestError("Enter the two-letter country code for the origin stated by the supplier.")
    if not quote or len(quote) > 1000 or quote not in reply["text"]:
        raise RequestError("Copy an exact excerpt of up to 1,000 characters from the supplier reply.")
    if request["stage"] == "verified":
        if reply["country"] == country and reply["quote"] == quote:
            return False
        raise RequestError("This reply already has a verification decision. Review its saved citation.", 409)

    stamp = now()
    if reply["claim_id"] and (quote, country) == (reply["quote"], reply["country"]):
        claim = reply["claim_id"]
        conn.execute("UPDATE claims SET status='approved', reviewed_at=?, reviewed_by='web-ui' WHERE id=?",
                     (stamp, claim))
    else:
        if reply["claim_id"]:
            conn.execute("UPDATE claims SET status='rejected', reviewed_at=?, reviewed_by='web-ui' WHERE id=?",
                         (stamp, reply["claim_id"]))
        claim = conn.execute(
            "INSERT INTO claims(doc_id, page, quote, subject_type, subject_ref, predicate, value, language,"
            " confidence, status, created_at, reviewed_at, reviewed_by) VALUES(?, 1, ?, 'input', ?,"
            " 'supplier_origin_country', ?, 'und', 'human-reviewed', 'approved', ?, ?, 'web-ui')",
            (doc_id, quote, request["component"], country, stamp, stamp)).lastrowid
        conn.execute("UPDATE supplier_responses SET claim_id=? WHERE doc_id=?", (claim, doc_id))
    audit(conn, "web-ui", "evidence:verified", "claim", claim,
          after={"doc_id": doc_id, "country": country, "quote": quote}, commit=False)
    return True
