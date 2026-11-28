"""Review-first web UI. No JS build step: server-rendered Jinja2 + forms.

Every mutating action writes an audit entry and redirects - the review trail
is the product. The word "qualified" is never rendered anywhere.
"""
from __future__ import annotations

import json
from pathlib import Path

from fastapi import FastAPI, Form, Request
from fastapi.responses import FileResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from . import APP_NAME, DISCLAIMER
from .config import PROJECT_ROOT, load_config
from .db import audit, connect, kv_get, kv_set, now
from .calc import run_calc
from .export import export_dossier
from .reconcile import reconcile

BASE = Path(__file__).resolve().parent
templates = Jinja2Templates(directory=str(BASE / "templates"))


def create_app(cfg=None):
    cfg = cfg or load_config()
    rules = json.loads((PROJECT_ROOT / "rules.json").read_text(encoding="utf-8"))
    app = FastAPI(title=APP_NAME)
    app.mount("/static", StaticFiles(directory=str(BASE / "static")), name="static")

    def conn():
        return connect(cfg.db_path)

    def base_ctx(request):
        c = conn()
        review = {"proposed": 0, "approved": 0, "rejected": 0}
        for r in c.execute("SELECT status, COUNT(*) AS n FROM claims GROUP BY status"):
            if r["status"] in review:
                review[r["status"]] = r["n"]
        open_flags = c.execute(
            "SELECT COUNT(*) AS n FROM flags WHERE status = 'open'").fetchone()["n"]
        c.close()
        return {"request": request, "app_name": APP_NAME, "disclaimer": DISCLAIMER,
                "product_line": cfg.product_line, "review": review, "open_flags": open_flags}

    # ----------------------------- overview -----------------------------
    @app.get("/")
    def overview(request: Request):
        ctx = base_ctx(request)
        c = conn()
        inputs = []
        for row in c.execute("SELECT * FROM inputs ORDER BY id"):
            ev = json.loads(row["evidence_json"] or "[]")
            nflags = c.execute(
                "SELECT COUNT(*) AS n FROM flags WHERE subject_ref = ? AND status = 'open'",
                (row["component_item"],)).fetchone()["n"]
            inputs.append(dict(row, evidence_count=len(ev), open_flags=nflags,
                               status=row["status"] or "unknown"))
        shot_row = c.execute(
            "SELECT snapshot_json FROM rvc_runs ORDER BY id DESC LIMIT 1").fetchone()
        snapshot = json.loads(shot_row["snapshot_json"]) if shot_row else None
        demands = [dict(r) for r in c.execute(
            "SELECT c.*, d.path AS dpath FROM claims c JOIN docs d ON d.id = c.doc_id"
            " WHERE c.predicate IN ('demand_cusma','demand_dpp')")]
        high_flags = [dict(r) for r in c.execute(
            "SELECT * FROM flags WHERE status = 'open' AND severity IN ('high','medium')"
            " ORDER BY CASE severity WHEN 'high' THEN 0 ELSE 1 END, id LIMIT 12")]
        flags_by_kind = [dict(r) for r in c.execute(
            "SELECT kind, severity, COUNT(*) AS n FROM flags WHERE status = 'open'"
            " GROUP BY kind, severity ORDER BY n DESC")]
        c.close()
        ctx.update({"inputs": inputs, "snapshot": snapshot, "demands": demands,
                    "high_flags": high_flags, "flags_by_kind": flags_by_kind})
        return templates.TemplateResponse(request, "overview.html", ctx)

    # ----------------------------- input detail -----------------------------
    @app.get("/input/{component}")
    def input_detail(request: Request, component: str):
        ctx = base_ctx(request)
        c = conn()
        row = c.execute("SELECT * FROM inputs WHERE component_item = ?",
                         (component,)).fetchone()
        if not row:
            c.close()
            return templates.TemplateResponse(request, "missing.html", {**ctx, "what": component})
        evidence = json.loads(row["evidence_json"] or "[]")
        claims = []
        for e in evidence:
            cl = None
            if e.get("claim_id"):
                cl = c.execute("SELECT * FROM claims WHERE id = ?", (e["claim_id"],)).fetchone()
            ev = dict(e)
            if cl:
                ev["claim"] = dict(cl)
            claims.append(ev)
        flags = [dict(r) for r in c.execute(
            "SELECT * FROM flags WHERE subject_ref = ? ORDER BY id", (component,))]
        hs = [dict(r) for r in c.execute(
            "SELECT * FROM hs_suggestions WHERE subject_ref = ?", (component,))]
        c.close()
        ctx.update({"input": dict(row), "evidence": claims, "flags": flags, "hs": hs})
        return templates.TemplateResponse(request, "input_detail.html", ctx)

    # ----------------------------- review actions -----------------------------
    @app.post("/claim/{claim_id}/{action}")
    def claim_action(request: Request, claim_id: int, action: str):
        if action not in ("approve", "reject", "repropose"):
            return RedirectResponse("/", 303)
        c = conn()
        row = c.execute("SELECT * FROM claims WHERE id = ?", (claim_id,)).fetchone()
        if row:
            new_status = {"approve": "approved", "reject": "rejected",
                          "repropose": "proposed"}[action]
            c.execute("UPDATE claims SET status = ?, reviewed_at = ?, reviewed_by = ?"
                      " WHERE id = ?", (new_status, now(), "web-ui", claim_id))
            audit(c, "web-ui", f"claim:{new_status}", "claim", str(claim_id),
                  before={"status": row["status"]}, after={"status": new_status})
            c.commit()
        c.close()
        return RedirectResponse(request.headers.get("referer") or "/", 303)

    @app.post("/hs/{hs_id}/{action}")
    def hs_action(request: Request, hs_id: int, action: str):
        if action not in ("confirm", "reject", "repropose"):
            return RedirectResponse("/", 303)
        c = conn()
        row = c.execute("SELECT * FROM hs_suggestions WHERE id = ?", (hs_id,)).fetchone()
        if row:
            new_status = {"confirm": "confirmed", "reject": "rejected",
                          "repropose": "proposed"}[action]
            c.execute("UPDATE hs_suggestions SET status = ?, reviewed_at = ?, reviewed_by = ?"
                      " WHERE id = ?", (new_status, now(), "web-ui", hs_id))
            audit(c, "web-ui", f"hs:{new_status}", "hs_suggestion", str(hs_id),
                  before={"status": row["status"]}, after={"status": new_status})
            c.commit()
        c.close()
        return RedirectResponse(request.headers.get("referer") or "/", 303)

    @app.post("/flag/{flag_id}/{action}")
    def flag_action(request: Request, flag_id: int, action: str):
        if action not in ("acknowledge", "resolve", "reopen"):
            return RedirectResponse("/flags", 303)
        c = conn()
        row = c.execute("SELECT * FROM flags WHERE id = ?", (flag_id,)).fetchone()
        if row:
            new_status = {"acknowledge": "acknowledged",
                          "resolve": "resolved", "reopen": "open"}[action]
            c.execute("UPDATE flags SET status = ?, resolved_at = ? WHERE id = ?",
                      (new_status, now() if new_status != "open" else None, flag_id))
            audit(c, "web-ui", f"flag:{new_status}", "flag", str(flag_id),
                  before={"status": row["status"]}, after={"status": new_status})
            c.commit()
        c.close()
        return RedirectResponse(request.headers.get("referer") or "/flags", 303)

    # ----------------------------- worksheet -----------------------------
    @app.get("/worksheet")
    def worksheet(request: Request):
        ctx = base_ctx(request)
        c = conn()
        row = c.execute("SELECT snapshot_json FROM rvc_runs ORDER BY id DESC LIMIT 1").fetchone()
        snapshot = None
        if not row:
            shot = run_calc(c, cfg, rules, actor="web-ui")
            snapshot = shot
        else:
            snapshot = json.loads(row["snapshot_json"])
        fx_stored = kv_get(c, "fx_usd_cad")
        needs_rebuild = (fx_stored is not None and
                          snapshot.get("fx", {}).get("usd_cad") != float(fx_stored))
        if needs_rebuild:
            snapshot = run_calc(c, cfg, rules, actor="web-ui")
        c.close()
        ctx.update({"snapshot": snapshot, "fx_stored": fx_stored})
        return templates.TemplateResponse(request, "worksheet.html", ctx)

    @app.post("/worksheet/fx")
    def set_fx(request: Request, rate: float = Form(...)):
        c = conn()
        before = kv_get(c, "fx_usd_cad")
        kv_set(c, "fx_usd_cad", f"{rate}")
        audit(c, "web-ui", "fx:set", "product_line", cfg.product_line,
              before={"USD_CAD": before}, after={"USD_CAD": rate,
                                                "note": "human-recorded decision"})
        run_calc(c, cfg, rules, actor="web-ui")
        c.close()
        return RedirectResponse("/worksheet", 303)

    # ----------------------------- flags board -----------------------------
    @app.get("/flags")
    def flags_board(request: Request, status: str = "open"):
        ctx = base_ctx(request)
        c = conn()
        q = ("SELECT * FROM flags WHERE status = ?"
             " ORDER BY CASE severity WHEN 'high' THEN 0 WHEN 'medium' THEN 1"
             " WHEN 'low' THEN 2 ELSE 3 END, id") if status != "all" else \
            "SELECT * FROM flags ORDER BY CASE severity WHEN 'high' THEN 0 WHEN 'medium'"\
            " THEN 1 WHEN 'low' THEN 2 ELSE 3 END, id"
        params = (status,) if status != "all" else ()
        rows = [dict(r) for r in c.execute(q, params)]
        for r in rows:
            if r["evidence_doc_id"]:
                d = c.execute("SELECT path FROM docs WHERE id = ?",
                              (r["evidence_doc_id"],)).fetchone()
                r["evidence_path"] = d["path"] if d else None
        counts = [dict(r) for r in c.execute(
            "SELECT status, COUNT(*) AS n FROM flags GROUP BY status")]
        c.close()
        ctx.update({"flags": rows, "status_filter": status, "counts": counts})
        return templates.TemplateResponse(request, "flags.html", ctx)

    # ----------------------------- document browser -----------------------------
    @app.get("/docs")
    def docs_list(request: Request):
        ctx = base_ctx(request)
        c = conn()
        rows = []
        for d in c.execute("SELECT * FROM docs ORDER BY id"):
            nclaims = c.execute("SELECT COUNT(*) AS n FROM claims WHERE doc_id = ?",
                                (d["id"],)).fetchone()["n"]
            dup = c.execute("SELECT path FROM docs WHERE id = ?",
                             (d["duplicate_of"],)).fetchone() if d["duplicate_of"] else None
            rows.append(dict(d, nclaims=nclaims, dup_path=dup["path"] if dup else None))
        c.close()
        ctx.update({"docs": rows})
        return templates.TemplateResponse(request, "docs.html", ctx)

    @app.get("/doc/{doc_id}")
    def doc_view(request: Request, doc_id: int, claim: int | None = None):
        ctx = base_ctx(request)
        c = conn()
        d = c.execute("SELECT * FROM docs WHERE id = ?", (doc_id,)).fetchone()
        if not d:
            c.close()
            return templates.TemplateResponse(request, "missing.html",
                                              {**ctx, "what": f"doc {doc_id}"})
        meta = json.loads(d["meta_json"] or "{}")
        pages = meta.get("pages") or []
        sensitive = bool(meta.get("sensitive"))
        cl = c.execute("SELECT * FROM claims WHERE id = ?", (claim,)).fetchone() if claim else None
        citing = [dict(r) for r in c.execute(
            "SELECT * FROM claims WHERE doc_id = ? ORDER BY id", (doc_id,))]
        c.close()

        import html as _html
        rendered = []
        for i, text in enumerate(pages, start=1):
            safe = _html.escape(text)
            if cl and cl["quote"]:
                q = _html.escape(cl["quote"])
                idx = safe.find(q)
                if idx >= 0:
                    safe = (safe[:idx] +
                            f'<mark id="c{cl["id"]}" class="hl">' + q + f'</mark>' +
                            safe[idx + len(q):])
            rendered.append(safe)

        ctx.update({"doc": dict(d), "pages": rendered,
                    "meta": {k: v for k, v in meta.items() if k != "pages"},
                    "sensitive": sensitive, "citing_claims": citing,
                    "focus_claim": dict(cl) if cl else None})
        return templates.TemplateResponse(request, "doc.html", ctx)

    # ----------------------------- export -----------------------------
    @app.get("/export")
    def export_now(request: Request):
        ctx = base_ctx(request)
        c = conn()
        files = None
        try:
            files = export_dossier(c, rules)
        finally:
            c.close()
        ctx.update({"files": files})
        return templates.TemplateResponse(request, "export.html", ctx)

    @app.get("/export/latest/{ext}")
    def export_latest(ext: str):
        c = conn()
        try:
            files = export_dossier(c, rules)
        finally:
            c.close()
        path = files["json"] if ext == "json" else files["csv"]
        return FileResponse(path, filename=Path(path).name)

    @app.post("/pipeline/rebuild")
    def rebuild(request: Request):
        c = conn()
        try:
            reconcile(c, cfg, rules, actor="web-ui")
            run_calc(c, cfg, rules, actor="web-ui")
        finally:
            c.close()
        return RedirectResponse("/", 303)

    return app
