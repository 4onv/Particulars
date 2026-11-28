"""Build the public, navigable sample from the shipped fictional document vault.

Each review outcome goes through the normal FastAPI decision route. The resulting
pages link to that outcome's worksheet and downloads, so visitors can explore
independently on static hosting with or without JavaScript.
"""
from __future__ import annotations

import argparse
from collections import deque
from contextlib import closing
from dataclasses import replace
import hashlib
import json
from pathlib import Path, PurePosixPath
import posixpath
import re
import shutil
from tempfile import TemporaryDirectory
from urllib.parse import parse_qs, urldefrag, urlsplit

from fastapi.testclient import TestClient
from jinja2 import Environment, FileSystemLoader
from lxml import html

from .calc import run_calc
from .config import Config, PROJECT_ROOT, load_config
from .db import connect
from .evidence import evidence_request
from .extract import extract_all
from .ingest import ingest
from .reconcile import reconcile
from .server import create_app


PAD_COMPONENT = "PC-ISOPAD-40A"
PUBLIC_FIXTURES = PROJECT_ROOT.parent / "fixtures"
REQUEST_PATH = f"/evidence-request/{PAD_COMPONENT}"
SAMPLE_QUOTE = "The country of origin of rubber isolator pad PC-ISOPAD-40A is Canada (CA)."
SAMPLE_DECLARATION = (
    "Fictional supplier reply · Particulars public demo\n"
    "Pacifica Components (Example) Ltd.\n"
    "Attachment A-1 · Invoice PC-26-0091\n\n" + SAMPLE_QUOTE
)


def page_file(route: str, state: str, evidence_stage: str = "draft") -> PurePosixPath:
    parsed = urlsplit(route)
    path = PurePosixPath(parsed.path.lstrip("/"))
    if ".." in path.parts:
        raise ValueError(f"Invalid sample route {route}")
    if path.parts[:1] == ("static",):
        return path
    root = PurePosixPath(".") if state == "proposed" else PurePosixPath("review", state)
    if evidence_stage != "draft":
        root = root / "supplier" / evidence_stage
    if path.parts[:2] == ("export", "latest"):
        return root / "downloads" / ("particulars-dossier." + path.name)
    query = parse_qs(parsed.query)
    if "claim" in query:
        path = path / "claim" / str(int(query["claim"][0]))
    if "status" in query:
        path = path / query["status"][0]
    return root / path / "index.html"


def workspace_root(key):
    if not re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", key):
        raise ValueError(f"Invalid workspace URL key {key!r}")
    return PurePosixPath(".") if key == "bramhaven" else PurePosixPath("workspaces", key)


def render_site(client: TestClient, output: Path, demo: dict, evidence_stage: str, asset_versions: dict):
    state = demo["state"]
    prefix = workspace_root(demo["workspace_key"])
    remaining = deque(["/"])
    visited = set()
    while remaining:
        route = remaining.popleft()
        if route in visited:
            continue
        visited.add(route)
        response = client.get(route)
        response.raise_for_status()
        current = prefix / page_file(route, state, evidence_stage)
        destination = output / current
        destination.parent.mkdir(parents=True, exist_ok=True)
        if current.suffix != ".html":
            if current.suffix == ".json" and state == "confirmation":
                dossier = response.json()
                dossier["sample_review"] = {"decision": "confirmation", "claim_id": demo["claim_id"]}
                destination.write_text(json.dumps(dossier, ensure_ascii=False, indent=2), encoding="utf-8")
            else:
                destination.write_bytes(response.content)
            continue

        document = html.document_fromstring(response.text)
        if document.xpath("//form"):
            raise ValueError(f"Public route {route} contains a server-only form")
        if not (document.xpath("//header//*[@data-language-choice]")
                and document.xpath("//header//*[@data-theme-toggle]")
                and document.xpath("//script[@src='/static/preferences.js']")):
            raise ValueError(f"Public route {route} is missing the shared workspace preferences")
        for node in document.xpath("//*[@href or @src]"):
            attr = "href" if "href" in node.attrib else "src"
            value = node.get(attr)
            if not value.startswith("/") or value.startswith("//"):
                continue
            target_route, fragment = urldefrag(value)
            if target_route.startswith("/__workspaces__/"):
                key = target_route.removeprefix("/__workspaces__/")
                target = workspace_root(key) / "index.html"
            elif target_route.startswith("/_sample/evidence/"):
                next_stage = target_route.split("/")[3]
                if next_stage not in ("received", "verified"):
                    raise ValueError(f"Unknown sample evidence stage: {next_stage}")
                target = prefix / page_file(REQUEST_PATH, state, next_stage)
            elif target_route.startswith("/_sample/"):
                target = prefix / page_file("/", target_route.split("/")[2], evidence_stage)
            else:
                target = page_file(target_route, state, evidence_stage)
                if target_route.startswith("/static/"):
                    if not (output / target).is_file():
                        raise FileNotFoundError(target)
                else:
                    target = prefix / target
                    remaining.append(target_route)

            relative = posixpath.relpath(target, current.parent)
            if target.name == "index.html":
                relative = posixpath.dirname(relative) + "/" if "/" in relative else "./"
            elif target in asset_versions:
                relative += "?v=" + asset_versions[target]
            node.set(attr, relative + ("#" + fragment if fragment else ""))
        destination.write_bytes(html.tostring(document, encoding="utf-8", method="html", doctype="<!doctype html>"))
    return len(visited)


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
              if p.is_file() and p.suffix != ".glb" and "turntable" not in p.name and p.suffix != ".txt"}
    core = sorted({url(path) for path in static} | {"./"})
    demo_files = {page_file(route, state, stage) for stage, routes in routes_by_stage.items() for route in routes
                  for state in ("proposed", "approved", "rejected", "confirmation")}
    demo_files.update(PurePosixPath(p.relative_to(output).as_posix())
                      for p in (output / "workspaces").rglob("*") if p.is_file())
    demo = sorted(url(path) for path in demo_files)
    worker = (PROJECT_ROOT / "app" / "service-worker.js").read_bytes()
    digest = hashlib.sha256(worker)
    for file in sorted(output.rglob("*")):
        if file.is_file():
            digest.update(file.relative_to(output).as_posix().encode())
            digest.update(file.read_bytes())
    config = f"const RELEASE={json.dumps(digest.hexdigest()[:12])}, CORE={json.dumps(core)}, DEMO={json.dumps(demo)};\n"
    (output / "service-worker.js").write_bytes(config.encode() + worker)


def build(output: Path):
    workspaces = json.loads((PUBLIC_FIXTURES / "public-workspaces.json").read_text(encoding="utf-8"))
    roots = {workspace_root(item["key"]) for item in workspaces}
    if len(roots) != len(workspaces) or workspace_root("bramhaven") not in roots:
        raise ValueError("The public workspace list needs unique URL keys and the primary Bramhaven demo")
    output.mkdir(parents=True, exist_ok=True)
    if any(output.iterdir()):
        raise ValueError(f"Choose an empty output directory: {output}")
    shutil.copytree(PROJECT_ROOT / "app" / "static", output / "static")
    templates = Environment(loader=FileSystemLoader(PROJECT_ROOT / "app" / "templates"), autoescape=True)
    # Pages share the same cached scripts and styles across every dossier state.
    asset_versions = {
        PurePosixPath(file.relative_to(output).as_posix()): hashlib.sha256(file.read_bytes()).hexdigest()[:12]
        for file in (output / "static").rglob("*") if file.suffix in {".css", ".js"}
    }
    offline_assets = {p.name: f"{p.name}?v={v}" for p, v in asset_versions.items() if p.parent == PurePosixPath("static")}
    (output / "static" / "offline.html").write_text(
        templates.get_template("offline.html").render(assets=offline_assets), encoding="utf-8")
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
            if key != "bramhaven":
                count = render_workspace(key, workspaces, output, scratch, asset_versions)
                print(f"{key}: {count} pages and downloads", flush=True)
    write_offline_worker(output, asset_versions, offline_routes)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path, help="empty destination for the Pages artifact")
    build(parser.parse_args().output)
