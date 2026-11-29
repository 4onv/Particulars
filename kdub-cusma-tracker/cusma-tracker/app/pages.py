"""Build the public workspace chooser and navigable fictional workspaces.

Each review outcome goes through the normal FastAPI decision route. The resulting
pages link to that outcome's worksheet and downloads, so visitors can explore
independently on static hosting with or without JavaScript.
"""
from __future__ import annotations

import argparse
from contextlib import closing
from dataclasses import replace
from html import escape as html_escape
import hashlib
import json
from pathlib import Path, PurePosixPath
import posixpath
import shutil
from zipfile import ZipFile, ZIP_DEFLATED
from tempfile import TemporaryDirectory

from fastapi.testclient import TestClient
from jinja2 import Environment, FileSystemLoader

from .calc import run_calc
from .config import Config, PROJECT_ROOT, load_config
from .db import connect
from .evidence import evidence_request
from .extract import extract_all
from .ingest import ingest
from .reconcile import reconcile
from .server import create_app
from .static_render import page_file, render_site, workspace_root, REQUEST_PATH


PAD_COMPONENT = "PC-ISOPAD-40A"
PUBLIC_FIXTURES = PROJECT_ROOT.parent / "fixtures"
SAMPLE_QUOTE = "The country of origin of rubber isolator pad PC-ISOPAD-40A is Canada (CA)."
SAMPLE_DECLARATION = (
    "Fictional supplier reply · Particulars public demo\n"
    "Pacifica Components (Example) Ltd.\n"
    "Attachment A-1 · Invoice PC-26-0091\n\n" + SAMPLE_QUOTE
)


def render_workspace(key, workspaces, output, scratch, asset_versions):
    workspace_root(key)
    fixture = PUBLIC_FIXTURES / key
    cfg = replace(load_config(fixture / "config.json"), vault_paths=[fixture / "vault"],
                  db_path=Path(scratch) / f"{key}.db", llm={"provider": "mock"})
    # Only copy authored translations from this shipped fictional workspace.
    for suffix in (".labels.json", ".readings.json"):
        source = fixture / ("tracker" + suffix)
        if source.exists():
            shutil.copyfile(source, cfg.db_path.with_suffix(suffix))
    rules_path = fixture / "rules.json"
    rules = json.loads(rules_path.read_text(encoding="utf-8")) if rules_path.is_file() else {}
    with closing(connect(cfg.db_path)) as conn:
        ingest(conn, cfg.vault_paths)
        extract_all(conn, cfg)
        reconcile(conn, cfg, rules)
        shot = run_calc(conn, cfg, rules)
        if not shot["inputs"]:
            raise ValueError(f"No bill of materials found for {cfg.product_line} in public fixture {key}")
    demo = {"state": "proposed", "workspace_key": key, "workspaces": workspaces}
    with TestClient(create_app(cfg, public_demo=demo, rules=rules)) as client:
        return render_site(client, output, demo, "draft", asset_versions)


def post_sample(client, route, data):
    result = client.post(route, data=data)
    if result.status_code != 303:
        raise RuntimeError(f"Could not build sample transition {route}: HTTP {result.status_code}")


def write_offline_worker(output, versions, routes_by_stage):
    def url(path):
        if path.name == "index.html":
            return "./" if path.parent == PurePosixPath(".") else path.parent.as_posix() + "/"
        return path.as_posix() + ("?v=" + versions[path] if path in versions else "")

    static = {PurePosixPath(p.relative_to(output).as_posix()) for p in (output / "static").rglob("*")
              if p.is_file() and "browser-runtime" not in p.relative_to(output / "static").parts
              and p.suffix != ".glb" and "turntable" not in p.name and p.suffix != ".txt"}
    core = sorted({url(path) for path in static} | {"./"})
    demo_files = {workspace_root("bramhaven") / page_file(route, state, stage) for stage, routes in routes_by_stage.items() for route in routes
                  for state in ("proposed", "approved", "rejected", "confirmation")}
    demo_files.update(PurePosixPath(p.relative_to(output).as_posix())
                      for workspace in (output / "workspaces").iterdir() if workspace.name != "bramhaven"
                      for p in workspace.rglob("*") if p.is_file())
    demo = sorted(url(path) for path in demo_files)
    worker = (PROJECT_ROOT / "app" / "service-worker.js").read_bytes()
    digest = hashlib.sha256(worker)
    for file in sorted(output.rglob("*")):
        if file.is_file():
            digest.update(file.relative_to(output).as_posix().encode())
            digest.update(file.read_bytes())
    config = f"const RELEASE={json.dumps(digest.hexdigest()[:12])}, CORE={json.dumps(core)}, DEMO={json.dumps(demo)};\n"
    (output / "service-worker.js").write_bytes(config.encode() + worker)


def asset_hashes():
    static_root = PROJECT_ROOT / "app" / "static"
    return {
        PurePosixPath("static", file.relative_to(static_root).as_posix()): hashlib.sha256(file.read_bytes()).hexdigest()[:12]
        for file in static_root.rglob("*") if file.suffix in {".css", ".js"}
    }


def legacy_links(output):
    """Existing shared Bramhaven source, review and download URLs remain reachable."""
    primary = output / workspace_root("bramhaven")
    for file in primary.rglob("*"):
        if not file.is_file():
            continue
        relative = file.relative_to(primary)
        if relative == Path("index.html"):
            continue
        old = output / relative
        old.parent.mkdir(parents=True, exist_ok=True)
        if old.suffix != ".html":
            shutil.copyfile(file, old)
            continue
        link = posixpath.relpath(file.parent.relative_to(output).as_posix(), old.parent.relative_to(output).as_posix()) + "/"
        url = html_escape(link, quote=True)
        old.write_text(f'<!doctype html><meta charset="utf-8"><meta http-equiv="refresh" content="0; url={url}">'
                       f'<title>Bramhaven · Particulars</title><a href="{url}">Bramhaven workspace</a>', encoding="utf-8")


def build(output: Path):
    workspaces = json.loads((PUBLIC_FIXTURES / "public-workspaces.json").read_text(encoding="utf-8"))
    roots = {workspace_root(item["key"]) for item in workspaces}
    if len(roots) != len(workspaces) or not {workspace_root("avonbrook"), workspace_root("bramhaven")} <= roots:
        raise ValueError("The public workspace list needs unique URL keys, the device workspace entry and Bramhaven")
    output.mkdir(parents=True, exist_ok=True)
    if any(output.iterdir()):
        raise ValueError(f"Choose an empty output directory: {output}")
    shutil.copytree(PROJECT_ROOT / "app" / "static", output / "static")
    templates = Environment(loader=FileSystemLoader(PROJECT_ROOT / "app" / "templates"), autoescape=True)
    # Pages share the same cached scripts and styles across every dossier state.
    asset_versions = asset_hashes()
    offline_assets = {p.name: f"{p.name}?v={v}" for p, v in asset_versions.items() if p.parent == PurePosixPath("static")}
    (output / "static" / "offline.html").write_text(
        templates.get_template("offline.html").render(assets=offline_assets, bootstrap_url=offline_assets["preference-bootstrap.js"]), encoding="utf-8")
    entry_assets = {k: "static/" + v for k, v in offline_assets.items()}
    (output / "index.html").write_text(templates.get_template("workspace_entry.html").render(
        workspaces=workspaces, assets=entry_assets, bootstrap_url=entry_assets["preference-bootstrap.js"]), encoding="utf-8")
    # A first visit in a clean browser has no service worker to resolve a device-only URL yet.
    (output / "device-workspace").mkdir()
    (output / "device-workspace" / "index.html").write_text(
        '<!doctype html><meta charset="utf-8"><meta http-equiv="refresh" content="0; url=../">'
        '<title>Particulars</title><a href="../">Open workspace</a>', encoding="utf-8")
    # A downloadable, fictional workspace demonstrates custom source headings.
    sample_source = PUBLIC_FIXTURES / "rivage"
    (output / "examples").mkdir()
    with ZipFile(output / "examples" / "rivage.zip", "w", compression=ZIP_DEFLATED) as archive:
        for source in sorted((sample_source / "vault").rglob("*")):
            if source.is_file():
                archive.write(source, source.relative_to(sample_source).as_posix())
        for name in ("config.json", "rules.json", "tracker.labels.json", "tracker.readings.json"):
            archive.write(sample_source / name, name)
    revised_example = output / "examples" / "rivage-revised.zip"
    shutil.copyfile(output / "examples" / "rivage.zip", revised_example)
    with ZipFile(revised_example, "a", compression=ZIP_DEFLATED) as archive:
        archive.writestr("vault/archives/lot-28/declaration-trame.txt",
                         "Trame Nord Inc.\nDéclaration du fournisseur pour Rivage Cycle Works\n"
                         "Article : P18-STRAP\nLot : TN-28\nPays d'origine : Canada\n")
    rules = json.loads((PROJECT_ROOT / "rules.json").read_text(encoding="utf-8"))
    with TemporaryDirectory() as scratch:
        # Never use an operator's configured vault, database or LLM in a public build.
        cfg = Config(vault_paths=[PROJECT_ROOT.parent / "mock_vault_FAKE_DATA"],
                     db_path=Path(scratch) / "seed.db")
        with closing(connect(cfg.db_path)) as conn:
            ingest(conn, cfg.vault_paths)
            extract_all(conn, cfg)
            reconcile(conn, cfg, rules)
            run_calc(conn, cfg, rules)
            material = conn.execute("SELECT evidence_json FROM inputs WHERE component_item=?",
                                    ("HW-FST-KIT-M10",)).fetchone()
            origin, = [e for e in json.loads(material["evidence_json"]) if e["type"] == "origin"
                       and not e.get("historical") and not e.get("pending_check")]
        # Build each supplier stage once, then branch its fastener decisions.
        # Both reviews retain their evidence, worksheet and exports in either order.
        offline_routes = {}
        for stage in ("draft", "received", "verified"):
            if stage != "draft":
                with TestClient(create_app(cfg), follow_redirects=False) as client:
                    if stage == "received":
                        post_sample(client, REQUEST_PATH + "/receive", {
                            "title": "Pacifica · Attachment A-1", "text": SAMPLE_DECLARATION})
                    else:
                        with closing(connect(cfg.db_path)) as conn:
                            reply = evidence_request(conn, cfg.product_line, PAD_COMPONENT)["response"]
                        post_sample(client, REQUEST_PATH + "/verify", {
                            "doc_id": reply["doc_id"], "country": "CA", "quote": SAMPLE_QUOTE})
            with closing(connect(cfg.db_path)) as conn:
                snapshot = conn.execute("SELECT snapshot_json FROM rvc_runs ORDER BY id DESC LIMIT 1").fetchone()
                baseline = json.loads(snapshot["snapshot_json"])["rvc"]["transaction_value"]["floor"]
                request = evidence_request(conn, cfg.product_line, PAD_COMPONENT)
                routes = {"/", "/docs", "/flags", "/flags?status=all", "/worksheet", "/export", REQUEST_PATH,
                          "/export/latest/json", "/export/latest/csv",
                          f"/doc/{origin['doc_id']}?claim={origin['claim_id']}",
                          f"/doc/{request['source_doc_id']}?claim={request['source_claim_id']}"}
                if reply := request["response"]:
                    routes.add(f"/doc/{reply['doc_id']}")
                    if reply["claim_id"]:
                        routes.add(f"/doc/{reply['doc_id']}?claim={reply['claim_id']}")
                for item in conn.execute("SELECT component_item, evidence_json FROM inputs WHERE product_line=?",
                                         (cfg.product_line,)):
                    routes.add("/input/" + item["component_item"])
                    for source in json.loads(item["evidence_json"] or "[]"):
                        if doc_id := source.get("doc_id"):
                            claim = f"?claim={source['claim_id']}" if source.get("claim_id") else ""
                            routes.add(f"/doc/{doc_id}{claim}")
                offline_routes[stage] = routes
            for state, action in (("proposed", None), ("approved", "approve"), ("rejected", "reject"), ("confirmation", None)):
                sample = replace(cfg, db_path=Path(scratch) / f"{state}-{stage}.db")
                shutil.copyfile(cfg.db_path, sample.db_path)
                demo = {"state": state, "claim_id": origin["claim_id"], "baseline": baseline,
                        "workspace_key": "bramhaven", "workspaces": workspaces,
                        "invoice_url": f"/doc/{origin['doc_id']}?claim={origin['claim_id']}",
                        "reply_country_name": "Canada", "reply_country": "CA", "reply_quote": SAMPLE_QUOTE}
                with TestClient(create_app(sample, public_demo=demo), follow_redirects=False) as client:
                    if action:
                        post_sample(client, f"/claim/{origin['claim_id']}/{action}", {})
                    count = render_site(client, output, demo, stage, asset_versions)
                    print(f"{state}/{stage}: {count} pages and downloads", flush=True)

        for workspace in workspaces:
            key = workspace["key"]
            if key not in ("avonbrook", "bramhaven"):
                count = render_workspace(key, workspaces, output, scratch, asset_versions)
                print(f"{key}: {count} pages and downloads", flush=True)
    legacy_links(output)
    write_offline_worker(output, asset_versions, offline_routes)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path, help="empty destination for the Pages artifact")
    build(parser.parse_args().output)
