"""Compare attributable origin evidence with the unconfirmed countries a reviewer can pursue."""
import json
from pathlib import Path
from urllib.parse import quote

from .evidence import evidence_request
from .reconcile import usable_origin_evidence


# Localized territory display names from Intl.DisplayNames (en-CA, fr-CA and es-MX).
NAMES = json.loads(Path(__file__).with_name("country_names.json").read_text(encoding="utf-8"))
NAMES.update(conflict=["Conflicting origins", "Origines contradictoires", "Orígenes contradictorios"],
             unknown=["Unresolved origin", "Origine indéterminée", "Origen sin determinar"])


def _bucket(codes):
    if len(codes) == 1:
        return next(iter(codes))
    return "conflict" if codes else "unknown"


def _groups(by_code, total):
    north_america = ("CA", "MX", "US")
    other = sorted(by_code.keys() - set(north_america) - {"conflict", "unknown"})
    result = []
    for code in (*north_america, *other, "conflict", "unknown"):
        rows = by_code.get(code, [])
        en, fr, es = NAMES[code]
        result.append({"code": code, "label": en, "label_fr": fr, "label_es": es, "count": len(rows),
                       "percent": round(100 * len(rows) / total, 1) if total else 0, "rows": rows})
    return result


def _next_step(status, material, sources, request):
    if status == "conflict":
        return "Compare conflicting sources", "Comparer les sources contradictoires", material + "#compare-sources"
    if request and request["stage"] != "verified":
        labels = ("Review supplier reply", "Vérifier la réponse du fournisseur") if request["stage"] == "received" else (
            "Request the referenced attachment", "Demander la pièce jointe indiquée")
        return *labels, "/evidence-request/" + quote(request["component"], safe="")
    if status in ("declared", "verified"):
        source = next(s for s in sources if s["eligible"])
        if status == "verified":
            labels = "Read verified evidence", "Lire le justificatif vérifié"
        elif source["kind"] == "mill":
            labels = "Review the mill report", "Vérifier le certificat d’usine"
        else:
            labels = "Review the origin declaration", "Vérifier la déclaration d’origine"
        return *labels, source["url"]
    if any(s["kind"] in ("origin", "mill") for s in sources):
        return "Confirm which material the source covers", "Confirmer la pièce visée par le document", material
    return "Obtain a part-specific origin declaration", "Obtenir une déclaration d’origine pour cette pièce", material + "#evidence-assistant"


def country_report(conn, product, inputs):
    """One vote per current BOM component. An address, quantity or price never votes."""
    documented, reported = {}, {}
    supported = 0
    for item in inputs:
        evidence = json.loads(item["evidence_json"] or "[]")
        eligible = usable_origin_evidence(evidence)
        eligible_ids = {id(source) for source in eligible}
        countries = {s["country"] for s in eligible}
        # Without a current document, show explicit leads, retaining disagreements.
        # A document attached by supplier alone is ambiguous even as a lead.
        cited = [s for s in evidence if s.get("doc_id") and not s.get("historical")
                 and s.get("claims_status") != "rejected"
                 and s["type"] in ("origin", "mill", "draft", "attachment_ref", "invoice_heat", "mill_heat")]
        leads = {s["country"] for s in cited if s.get("country") and
                 (s["type"] == "draft" or s.get("matched_part") or id(s) in eligible_ids)}
        sources = []
        seen = set()
        for s in sorted(cited, key=lambda s: (id(s) not in eligible_ids, s.get("claims_status") != "approved")):
            url = f"/doc/{s['doc_id']}"
            if s.get("claim_id"):
                url += f"?claim={s['claim_id']}#c{s['claim_id']}"
            if url in seen:
                continue
            seen.add(url)
            sources.append({"code": s.get("country"), "kind": s["type"], "eligible": id(s) in eligible_ids,
                            "name": (s.get("path") or "").replace("\\", "/").rsplit("/", 1)[-1],
                            "page": s.get("page") or 1, "url": url, "quote": s.get("quote") or ""})
        material_url = "/input/" + quote(item["component_item"], safe="")
        request = (evidence_request(conn, product, item["component_item"])
                   if any(s["kind"] == "attachment_ref" for s in sources) else None)
        action, action_fr, action_url = _next_step(item["status"], material_url, sources, request)
        row = {"component": item["component_item"], "description": item["description"],
               "supplier": item["supplier_name"] or item["vendor_code"], "status": item["status"],
               "lead_codes": sorted(countries or leads), "documented": len(countries) == 1,
               "material_url": material_url,
               "citations": sources, "action": action, "action_fr": action_fr, "action_url": action_url}
        documented.setdefault(_bucket(countries), []).append(row)
        reported.setdefault(_bucket(countries or leads), []).append(row)
        supported += len(countries) == 1
    total = len(inputs)
    return {"total": total, "documented_count": supported,
            "groups": _groups(documented, total), "reported_groups": _groups(reported, total)}
