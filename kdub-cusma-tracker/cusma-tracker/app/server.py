"""Review-first web UI. No JS build step: server-rendered Jinja2 + forms.

Every mutating action writes an audit entry and redirects - the review trail
is the product. The word "qualified" is never rendered anywhere.
"""
from __future__ import annotations

import io
import json
import sys
from contextlib import closing
from ipaddress import ip_address
from pathlib import Path
from urllib.parse import quote as url_quote, urlsplit

if sys.platform == "emscripten":
    # No HTTP server or background threads are needed to render local snapshots.
    from .browser_routes import Form, HTTPException, Jinja2Templates, Request, Response
else:
    from fastapi import FastAPI, Form, HTTPException, Request
    from fastapi.responses import RedirectResponse, Response
    from fastapi.staticfiles import StaticFiles
    from fastapi.templating import Jinja2Templates

from . import APP_NAME, DISCLAIMER
from .config import PROJECT_ROOT, load_config
from .db import audit, connect, flag_review_history, kv_get, kv_set, now, usd_cad_rate
from .calc import run_calc
from .bom_tables import inspect_bom_tables
from .export import build_dossier, flag_inventory, write_dossier_csv
from .evidence import RequestError, evidence_request, receive_response, record_followup, verify_response, waiting_for_supplier
from .evidence_assistant import assistant_context
from .country_report import NAMES as COUNTRY_NAMES, country_report
from .reconcile import reconcile
from .readings import catalog, label_reader, reading

BASE = Path(__file__).resolve().parent
templates = Jinja2Templates(directory=str(BASE / "templates"))
templates.env.filters["filename"] = lambda path: str(path or "").replace("\\", "/").rsplit("/", 1)[-1]


def back_to_review(request, fallback):
    source = urlsplit(request.headers.get("referer", ""))
    origin = urlsplit(str(request.base_url))
    if ((source.scheme, source.netloc) == (origin.scheme, origin.netloc)
            and source.path.startswith("/") and not source.path.startswith("//")
            and "\\" not in source.path):
        return RedirectResponse(source.path + ("?" + source.query if source.query else ""), 303)
    return RedirectResponse(fallback, 303)


def create_app(cfg=None, *, public_demo=None, rules=None, snapshot_routes=False):
    cfg = cfg or load_config()
    if rules is None:
        rules = json.loads((PROJECT_ROOT / "rules.json").read_text(encoding="utf-8"))
    if snapshot_routes:
        from .browser_routes import SnapshotRoutes
        app = SnapshotRoutes()
    else:
        app = FastAPI(title=APP_NAME, docs_url="/api/docs")
        app.mount("/static", StaticFiles(directory=str(BASE / "static")), name="static")

    fixture = (PROJECT_ROOT.parent / "mock_vault_FAKE_DATA").resolve()
    sample = bool(cfg.vault_paths) and all(Path(p).resolve() == fixture for p in cfg.vault_paths)
    workspaces = public_demo.get("workspaces", []) if public_demo else []
    workspace_key = public_demo.get("workspace_key") if public_demo else None
    selected = next((w for w in workspaces if w["key"] == workspace_key), {})
    record_review_ip = not public_demo and cfg.server.get("record_review_ip") is True
    workspace_name = ((cfg.workspace_name or cfg.product_line) if public_demo and public_demo.get("device_pack") else
                      selected.get("name") or cfg.workspace_name or ("Bramhaven Precision" if sample else ""))

    def conn():
        return connect(cfg.db_path)

    def base_ctx(request, c):
        open_flags = c.execute(
            "SELECT COUNT(*) AS n FROM flags WHERE status = 'open' AND severity != 'info'").fetchone()["n"]
        return {"request": request, "app_name": APP_NAME, "disclaimer": DISCLAIMER, "public_demo": public_demo,
                "workspace_name": workspace_name, "workspace_key": workspace_key, "workspaces": workspaces,
                "sample_vault": sample, "label_reading": label_reader(cfg.db_path, sample=sample),
                "product_line": cfg.product_line, "open_flags": open_flags,
                "flag_inventory": flag_inventory(c) if public_demo else None}

    # ----------------------------- overview -----------------------------
    @app.get("/")
    def overview(request: Request):
        c = conn()
        ctx = base_ctx(request, c)
        ctx["evidence_request"] = evidence_request(c, cfg.product_line)
        ctx["supplier_followups"] = [] if public_demo else waiting_for_supplier(c, cfg.product_line)
        inputs = []
        for row in c.execute(
                "SELECT i.*, s.name AS supplier_name, COALESCE(f.n, 0) AS open_flags"
                " FROM inputs i LEFT JOIN suppliers s ON i.supplier_id=s.id"
                " LEFT JOIN (SELECT subject_ref, COUNT(*) AS n FROM flags"
                " WHERE status='open' AND severity != 'info' GROUP BY subject_ref) f ON f.subject_ref=i.component_item"
                " WHERE i.product_line=? ORDER BY i.id", (cfg.product_line,)):
            ev = json.loads(row["evidence_json"] or "[]")
            inputs.append(dict(row, evidence_count=sum(bool(e.get("doc_id")) for e in ev),
                               status=row["status"] or "unknown"))
        shot_row = c.execute(
            "SELECT snapshot_json FROM rvc_runs ORDER BY id DESC LIMIT 1").fetchone()
        snapshot = json.loads(shot_row["snapshot_json"]) if shot_row else None
        demands = [dict(r) for r in c.execute(
            "SELECT c.*, d.path AS dpath FROM active_claims c JOIN docs d ON d.id = c.doc_id"
            " WHERE c.predicate IN ('demand_cusma','demand_dpp')")]
        priority_query = "SELECT * FROM flags WHERE severity IN ('high','medium')"
        if not public_demo:
            priority_query += " AND status='open'"
        high_flags = [dict(r) for r in c.execute(priority_query
            + " ORDER BY CASE severity WHEN 'high' THEN 0 ELSE 1 END, id"
            + ("" if public_demo else " LIMIT 3"))]
        document_count = c.execute("SELECT COUNT(*) AS n FROM docs").fetchone()["n"]
        ctx["country_report"] = country_report(c, cfg.product_line, inputs)
        ctx["scan_report"] = json.loads(kv_get(c, "browser_ocr_report", "null"))
        c.close()
        origins = dict.fromkeys(("verified", "declared", "conflict", "unknown"), 0)
        for item in inputs:
            origins[item["status"]] += 1
        description = rules.get("product_lines", {}).get(cfg.product_line, {}).get("description", "")
        display_name = description.split(" (")[0].title().replace(" Assy", " assembly")
        ctx.update({"inputs": inputs, "snapshot": snapshot, "demands": demands,
                    "high_flags": high_flags, "origin_counts": origins,
                    "document_count": document_count, "product_name": display_name})
        return templates.TemplateResponse(request, "overview.html", ctx)

    # ----------------------------- input detail -----------------------------
    @app.get("/input/{component}")
    def input_detail(request: Request, component: str):
        c = conn()
        ctx = base_ctx(request, c)
        row = c.execute("SELECT * FROM inputs WHERE component_item = ?",
                         (component,)).fetchone()
        if not row:
            c.close()
            return templates.TemplateResponse(request, "missing.html", {**ctx, "what": component}, status_code=404)
        evidence = json.loads(row["evidence_json"] or "[]")
        readings = catalog(cfg.db_path, sample=ctx["sample_vault"])
        for source in evidence:
            source["reading"] = reading(readings, source.get("quote"))
        if any(e["type"] == "attachment_ref" for e in evidence):
            ctx["evidence_request"] = evidence_request(c, cfg.product_line, component)
        evidence.sort(key=lambda e: (bool(e.get("historical")), e.get("claims_status") == "rejected",
                                     e["type"] not in ("origin", "mill")))
        flags = [dict(r) for r in c.execute(
            "SELECT * FROM flags WHERE subject_ref = ? ORDER BY id", (component,))]
        hs = [dict(r) for r in c.execute(
            "SELECT * FROM hs_suggestions WHERE subject_ref = ?", (component,))]
        c.close()
        comparison = {}
        if row["status"] == "conflict":
            for source in evidence:
                if (source["type"] in ("origin", "mill") and source.get("country")
                        and not source.get("historical") and not source.get("pending_check")
                        and source.get("claims_status") != "rejected" and source.get("quote")):
                    code = source["country"]
                    comparison.setdefault(code, {**source, "country_names": COUNTRY_NAMES.get(code, [code] * 3)})
        ctx.update({"input": dict(row), "evidence": evidence, "flags": flags, "hs": hs,
                    "assistant_context": assistant_context(row, evidence, ctx.get("evidence_request")),
                    "conflicting_sources": list(comparison.values())})
        return templates.TemplateResponse(request, "input_detail.html", ctx)

    # ----------------------------- supplier evidence request -----------------------------
    def get_request(c, component):
        details = evidence_request(c, cfg.product_line, component)
        if details is None:
            raise HTTPException(404, "No attributable invoice attachment request for this material")
        return details

    def request_view(request, component, submitted=None, error=None):
        with closing(conn()) as c:
            ctx = base_ctx(request, c)
            ctx["evidence_request"] = get_request(c, component)
            readings = catalog(cfg.db_path, sample=ctx["sample_vault"])
            item = ctx["evidence_request"]
            item["source_reading"] = reading(readings, item["source_quote"])
            if item["response"]:
                reply = item["response"]
                reply["text_reading"] = reading(readings, reply["text"])
                reply["quote_reading"] = reading(readings, reply["quote"])
            if public_demo:
                ctx["example_quote_reading"] = reading(readings, public_demo.get("reply_quote"))
        ctx.update(error=str(error) if error else None, submitted=submitted or {})
        return templates.TemplateResponse(request, "evidence_request.html", ctx,
                                          status_code=error.status if error else 200)

    @app.get("/evidence-request/{component}")
    def supplier_request_page(request: Request, component: str):
        return request_view(request, component)

    def write_request(request, component, source_claim_id, submitted, update):
        try:
            with closing(conn()) as c, c:
                c.execute("BEGIN IMMEDIATE")
                details = get_request(c, component)
                if source_claim_id and str(details["source_claim_id"]) != source_claim_id:
                    raise RequestError("The invoice reference changed. Review the current request.", 409)
                if update(c, details):
                    reconcile(c, cfg, rules, actor="web-ui", commit=False)
                    run_calc(c, cfg, rules, actor="web-ui", commit=False)
        except RequestError as exc:
            return request_view(request, component, submitted, exc)
        return RedirectResponse("/evidence-request/" + url_quote(component, safe=""), 303)

    @app.post("/evidence-request/{component}/receive")
    def supplier_receive(request: Request, component: str, title: str = Form(""), text: str = Form(""),
                         previous_doc_id: int | None = Form(None), source_claim_id: str = Form("")):
        return write_request(request, component, source_claim_id, {"title": title, "text": text},
                             lambda c, d: receive_response(c, cfg.product_line, d, title, text, previous_doc_id))

    @app.post("/evidence-request/{component}/follow-up/{action}")
    def supplier_followup(request: Request, component: str, action: str, source_claim_id: str = Form(...),
                          sent_on: str = Form(""), follow_up_on: str = Form("")):
        if public_demo:
            raise HTTPException(405, "Public workspaces save follow-ups on this device")
        return write_request(request, component, source_claim_id, {"sent_on": sent_on, "follow_up_on": follow_up_on},
                             lambda c, d: record_followup(c, cfg.product_line, d, sent_on, follow_up_on, action))

    @app.post("/evidence-request/{component}/verify")
    def supplier_verify(request: Request, component: str, country: str = Form(""), quote: str = Form(""),
                        doc_id: int | None = Form(None), source_claim_id: str = Form("")):
        return write_request(request, component, source_claim_id, {"country": country, "quote": quote},
                             lambda c, d: verify_response(c, d, doc_id, country, quote))

    # ----------------------------- review actions -----------------------------
    @app.post("/claim/{claim_id}/{action}")
    def claim_action(request: Request, claim_id: int, action: str):
        if action not in ("approve", "reject", "repropose"):
            return RedirectResponse("/", 303)
        new_status = {"approve": "approved", "reject": "rejected", "repropose": "proposed"}[action]
        with closing(conn()) as c, c:
            c.execute("BEGIN IMMEDIATE")
            row = c.execute("SELECT status FROM claims WHERE id = ?", (claim_id,)).fetchone()
            if not row:
                raise HTTPException(404, "Claim not found")
            if row["status"] != new_status:
                c.execute("UPDATE claims SET status=?, reviewed_at=?, reviewed_by='web-ui' WHERE id=?",
                          (new_status, now(), claim_id))
                audit(c, "web-ui", f"claim:{new_status}", "claim", str(claim_id),
                      before={"status": row["status"]}, after={"status": new_status}, commit=False)
                reconcile(c, cfg, rules, actor="web-ui", commit=False)
                run_calc(c, cfg, rules, actor="web-ui", commit=False)
        return back_to_review(request, "/")

    @app.post("/hs/{hs_id}/{action}")
    def hs_action(request: Request, hs_id: int, action: str):
        if action not in ("confirm", "reject", "repropose"):
            return RedirectResponse("/", 303)
        new_status = {"confirm": "confirmed", "reject": "rejected", "repropose": "proposed"}[action]
        with closing(conn()) as c, c:
            c.execute("BEGIN IMMEDIATE")
            row = c.execute("SELECT status FROM hs_suggestions WHERE id=?", (hs_id,)).fetchone()
            if not row:
                raise HTTPException(404, "Classification suggestion not found")
            if row["status"] != new_status:
                c.execute("UPDATE hs_suggestions SET status=?, reviewed_at=?, reviewed_by='web-ui'"
                          " WHERE id=?", (new_status, now(), hs_id))
                audit(c, "web-ui", f"hs:{new_status}", "hs_suggestion", str(hs_id),
                      before={"status": row["status"]}, after={"status": new_status}, commit=False)
        return back_to_review(request, "/")

    @app.post("/flag/{flag_id}/{action}")
    def flag_action(request: Request, flag_id: int, action: str, return_queue: str = ""):
        statuses = {"acknowledge": "acknowledged", "confirm": "confirmed", "dismiss": "dismissed",
                    "resolve": "resolved", "reopen": "open"}
        if action not in statuses:
            return RedirectResponse("/flags", 303)
        new_status = statuses[action]
        with closing(conn()) as c, c:
            c.execute("BEGIN IMMEDIATE")
            row = c.execute("SELECT status, severity FROM flags WHERE id=?", (flag_id,)).fetchone()
            if not row:
                raise HTTPException(404, "Flag not found")
            if row["status"] != new_status:
                c.execute("UPDATE flags SET status=?, resolved_at=? WHERE id=?",
                          (new_status, now() if new_status in ("resolved", "dismissed") else None, flag_id))
                decision = {"status": new_status}
                if record_review_ip and request.client:
                    try:
                        decision["peer_ip"] = str(ip_address(request.client.host))
                    except ValueError:
                        pass  # Some ASGI transports have no IP peer.
                audit(c, "web-ui", f"flag:{new_status}", "flag", str(flag_id),
                      before={"status": row["status"]}, after=decision, commit=False)
                run_calc(c, cfg, rules, actor="web-ui", commit=False)
        if (return_queue in ("open", "all") and action in ("confirm", "dismiss")
                and row["severity"] != "info" and row["status"] == "open"):
            return RedirectResponse(f"/flags?status={return_queue}&reviewed={flag_id}#decision-saved", 303)
        review_tab = "notes" if row["severity"] == "info" and new_status == "open" else new_status
        return RedirectResponse(f"/flags?status={review_tab}#flag-{flag_id}", 303)

    # ----------------------------- worksheet -----------------------------
    @app.get("/worksheet")
    def worksheet(request: Request):
        c = conn()
        ctx = base_ctx(request, c)
        row = c.execute("SELECT snapshot_json FROM rvc_runs ORDER BY id DESC LIMIT 1").fetchone()
        snapshot = json.loads(row["snapshot_json"]) if row else None
        rate, _ = usd_cad_rate(c, cfg.fx)
        if snapshot is None or snapshot.get("fx", {}).get("usd_cad") != rate:
            snapshot = run_calc(c, cfg, rules, actor="web-ui")
        product_hs = c.execute("SELECT * FROM hs_suggestions WHERE subject_ref=?", (cfg.product_line,)).fetchall()
        c.close()
        ctx.update({"snapshot": snapshot, "product_hs": product_hs})
        return templates.TemplateResponse(request, "worksheet.html", ctx)

    @app.post("/worksheet/fx")
    def set_fx(request: Request, rate: float = Form(..., gt=0, allow_inf_nan=False)):
        with closing(conn()) as c, c:
            c.execute("BEGIN IMMEDIATE")
            before = kv_get(c, "fx_usd_cad")
            kv_set(c, "fx_usd_cad", f"{rate}", commit=False)
            audit(c, "web-ui", "fx:set", "product_line", cfg.product_line,
                  before={"USD_CAD": before}, after={"USD_CAD": rate}, commit=False)
            reconcile(c, cfg, rules, actor="web-ui", commit=False)
            run_calc(c, cfg, rules, actor="web-ui", commit=False)
        return RedirectResponse("/worksheet", 303)

    # ----------------------------- flags board -----------------------------
    @app.get("/flags")
    def flags_board(request: Request, status: str = "open", reviewed: int | None = None):
        c = conn()
        ctx = base_ctx(request, c)
        ctx["evidence_request"] = evidence_request(c, cfg.product_line)
        if status not in ("open", "confirmed", "dismissed", "resolved", "acknowledged", "all", "notes"):
            status = "open"
        queue = "CASE WHEN f.status='open' AND f.severity='info' THEN 'notes' ELSE f.status END"
        where = "" if public_demo or status == "all" else f" WHERE {queue} = ?"
        params = (status,) if where else ()
        if where and status == "open" and reviewed is not None:
            # Keep the hidden, just-reviewed row in order as the cursor for the next finding.
            where += " OR f.id = ?"
            params += (reviewed,)
        rows = [dict(r) for r in c.execute(
            f"SELECT f.*, {queue} AS queue, d.path AS evidence_path, CASE WHEN f.kind = 'BOM_MAPPING'"
            " THEN json_extract(NULLIF(d.meta_json,''), '$.bom_import_issues') END AS mapping_issues"
            " FROM flags f LEFT JOIN docs d ON d.id=f.evidence_doc_id"
            + where + " ORDER BY CASE f.severity WHEN 'high' THEN 0 WHEN 'medium' THEN 1"
            " WHEN 'low' THEN 2 ELSE 3 END, f.id", params)]
        secondary_sources = {}
        for source in c.execute(
                "SELECT fd.flag_id, d.id, d.path FROM flag_documents fd JOIN flags f ON f.id=fd.flag_id"
                " JOIN docs d ON d.id=fd.doc_id WHERE d.id IS NOT f.evidence_doc_id ORDER BY d.path, d.id"):
            secondary_sources.setdefault(source["flag_id"], []).append(source)
        histories = flag_review_history(c)
        for finding in rows:
            finding["review_history"] = histories.get(finding["id"], [])
            finding["other_documents"] = secondary_sources.get(finding["id"], [])
            for issue in json.loads(finding.pop("mapping_issues") or "[]"):
                page, row = issue["page"], issue["header_row"]
                if finding["message"] == f"BOM table on page {page}, row {row}: {issue['en']}":
                    finding["message_fr"] = f"Nomenclature à la page {page}, ligne {row}. {issue['fr']}"
                    if issue.get("es"):
                        finding["message_es"] = f"Lista de materiales en la página {page}, fila {row}. {issue['es']}"
                    break
        counts = dict(c.execute(f"SELECT {queue}, COUNT(*) FROM flags f GROUP BY 1"))
        counts["all"] = sum(counts.values())
        kinds = [dict(r) for r in c.execute(
            "SELECT kind, SUM(status='open' AND severity!='info') AS n FROM flags"
            " WHERE severity!='info' GROUP BY kind ORDER BY n DESC, kind")]
        c.close()
        receipt = None
        if not public_demo and reviewed and status in ("open", "all") and histories.get(reviewed):
            for position, finding in enumerate(rows):
                if finding["id"] == reviewed and finding["status"] in ("confirmed", "dismissed"):
                    remaining = rows[position + 1:] + rows[:position]
                    next_id = next((item["id"] for item in remaining if item["queue"] == "open"), None)
                    receipt = {"id": reviewed, "next_id": next_id, **histories[reviewed][-1]}
                    break
        ctx.update({"flags": rows, "status_filter": status, "counts": counts, "review_kinds": kinds, "receipt": receipt,
                    "record_review_ip": record_review_ip})
        return templates.TemplateResponse(request, "flags.html", ctx)

    # ----------------------------- document browser -----------------------------
    @app.get("/docs")
    def docs_list(request: Request):
        c = conn()
        ctx = base_ctx(request, c)
        rows = c.execute(
            "SELECT d.id, d.path, d.kind, d.language, d.sha256, d.duplicate_of, original.path AS dup_path,"
            " CASE WHEN d.kind IN ('csv', 'xlsx') AND d.duplicate_of IS NULL"
            " AND COALESCE(json_extract(NULLIF(d.meta_json,''), '$.sensitive'), 0) = 0"
            " THEN json_extract(NULLIF(d.meta_json,''), '$.pages') END AS table_pages,"
            " json_extract(NULLIF(d.meta_json, ''), '$.sensitive') AS sensitive, COALESCE(n.total, 0) AS nclaims"
            " FROM docs d LEFT JOIN docs original ON original.id=d.duplicate_of"
            " LEFT JOIN (SELECT doc_id, COUNT(*) AS total FROM claims GROUP BY doc_id) n ON n.doc_id=d.id"
            " ORDER BY d.id").fetchall()
        # Search for identifiers already linked to the document without including its body.
        references = {}
        for doc_id, reference in c.execute(
            "SELECT doc_id, subject_ref FROM claims WHERE subject_type IN ('input','bom_line','ap_entry','supplier')"
            " UNION SELECT doc_id, value FROM claims WHERE predicate IN"
            " ('invoice_no','cert_no','report_no','po_ref','heat_no','parent_item','vendor_code','vendor_alias')"
            " OR (subject_type='supplier' AND predicate='name')"
            " UNION SELECT fd.doc_id, i.component_item FROM flag_documents fd"
            " JOIN flags f ON f.id=fd.flag_id JOIN inputs i ON i.component_item=f.subject_ref"
            " ORDER BY 1, 2"
        ):
            if reference:
                references.setdefault(doc_id, []).append(reference)
        c.close()
        documents = []
        example = None
        for row in rows:
            doc = dict(row)
            doc["search_refs"] = references.get(doc["id"], []) if not doc["sensitive"] else []
            table_pages = doc.pop("table_pages")
            tables = inspect_bom_tables(doc, json.loads(table_pages), cfg.bom_columns) if table_pages else []
            doc["has_mapping"] = bool(tables)
            if example is None and any(table["row_count"] for table in tables):
                example = doc["id"]
            documents.append(doc)
        ctx.update({"docs": documents, "mapping_example": example})
        return templates.TemplateResponse(request, "docs.html", ctx)

    @app.get("/doc/{doc_id}")
    def doc_view(request: Request, doc_id: int, claim: int | None = None):
        c = conn()
        ctx = base_ctx(request, c)
        d = c.execute("SELECT * FROM docs WHERE id = ?", (doc_id,)).fetchone()
        if not d:
            c.close()
            return templates.TemplateResponse(request, "missing.html",
                                              {**ctx, "what": f"doc {doc_id}"}, status_code=404)
        meta = json.loads(d["meta_json"] or "{}")
        pages = meta.get("pages") or []
        sensitive = bool(meta.get("sensitive"))
        cl = c.execute("SELECT * FROM claims WHERE id=? AND doc_id=?", (claim, doc_id)).fetchone() if claim else None
        citing = [dict(r) for r in c.execute(
            "SELECT * FROM claims WHERE doc_id = ? ORDER BY id", (doc_id,))]
        document_flags = c.execute(
            "SELECT f.id,f.kind,f.subject_ref,f.status,f.severity,"
            " CASE WHEN c.subject_type='ap_entry' THEN c.subject_ref END AS invoice_number"
            " FROM flag_documents fd JOIN flags f ON f.id=fd.flag_id"
            " LEFT JOIN claims c ON c.id=f.evidence_claim_id WHERE fd.doc_id=?"
            " ORDER BY CASE WHEN f.status IN ('open','confirmed','acknowledged') THEN 0 ELSE 1 END,"
            " CASE f.severity WHEN 'high' THEN 0 WHEN 'medium' THEN 1 WHEN 'low' THEN 2 ELSE 3 END,f.id",
            (doc_id,)).fetchall()
        c.close()

        import html as _html
        readings = {} if sensitive else catalog(cfg.db_path, sample=ctx["sample_vault"])
        for source in citing:
            source["reading"] = reading(readings, source.get("quote"))
        rendered = []
        for i, text in enumerate(pages, start=1):
            safe = _html.escape(text)
            if cl and cl["page"] == i and cl["quote"]:
                q = _html.escape(cl["quote"])
                idx = safe.find(q)
                if idx >= 0:
                    safe = (safe[:idx] +
                            f'<mark id="c{cl["id"]}" class="hl">' + q + f'</mark>' +
                            safe[idx + len(q):])
            rendered.append({"original": safe, "reading": reading(readings, text)})

        ctx.update({"doc": dict(d), "pages": rendered, "document_flags": document_flags,
                    "import_tables": [] if sensitive or d["duplicate_of"] else inspect_bom_tables(d, pages, cfg.bom_columns),
                    "meta": {k: v for k, v in meta.items() if k != "pages"},
                    "sensitive": sensitive, "citing_claims": citing,
                    "focus_claim": dict(cl, reading=reading(readings, cl["quote"])) if cl else None})
        return templates.TemplateResponse(request, "doc.html", ctx)

    # ----------------------------- export -----------------------------
    @app.get("/export")
    def export_now(request: Request):
        with closing(conn()) as c:
            ctx = base_ctx(request, c)
            review = {"proposed": 0, "approved": 0, "rejected": 0}
            review.update(c.execute("SELECT status, COUNT(*) FROM claims GROUP BY status"))
            ctx["review"] = review
        return templates.TemplateResponse(request, "export.html", ctx)

    @app.get("/export/latest/{ext}")
    def export_latest(ext: str):
        if ext not in ("json", "csv"):
            raise HTTPException(404, "Unknown dossier format")
        with closing(conn()) as c:
            c.execute("BEGIN")
            dossier = build_dossier(c, rules)
        if ext == "json":
            content, media = json.dumps(dossier, indent=2, ensure_ascii=False), "application/json"
        else:
            stream = io.StringIO(newline="")
            write_dossier_csv(dossier, stream)
            content, media = stream.getvalue(), "text/csv"
        return Response(content, media_type=media, headers={
            "Content-Disposition": f'attachment; filename="particulars-dossier.{ext}"'})

    @app.post("/pipeline/rebuild")
    def rebuild(request: Request):
        with closing(conn()) as c, c:
            c.execute("BEGIN IMMEDIATE")
            reconcile(c, cfg, rules, actor="web-ui", commit=False)
            run_calc(c, cfg, rules, actor="web-ui", commit=False)
        return RedirectResponse("/", 303)

    return app
