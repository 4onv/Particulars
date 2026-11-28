"""Build the public, navigable sample from the shipped fictional document vault.

Each review outcome goes through the normal FastAPI decision route. The resulting
pages link to that outcome's worksheet and downloads, so visitors can explore
independently on static hosting. Review reasons stay in the visitor’s browser.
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
import shutil
from tempfile import TemporaryDirectory
from urllib.parse import parse_qs, urldefrag, urlsplit

from fastapi.testclient import TestClient
from lxml import html

from .calc import run_calc
from .config import Config, PROJECT_ROOT
from .db import connect
from .extract import extract_all
from .ingest import ingest
from .reconcile import reconcile
from .server import create_app


def page_file(route: str, state: str) -> PurePosixPath:
    parsed = urlsplit(route)
    path = PurePosixPath(parsed.path.lstrip("/"))
    if ".." in path.parts:
        raise ValueError(f"Invalid sample route {route}")
    if path.parts[:1] == ("static",) or path.name == "app.webmanifest":
        return path
    root = PurePosixPath(".") if state == "proposed" else PurePosixPath("review", state)
    if path.parts[:2] == ("export", "latest"):
        return root / "downloads" / ("particulars-dossier." + path.name)
    query = parse_qs(parsed.query)
    if "claim" in query:
        path = path / "claim" / str(int(query["claim"][0]))
    if "status" in query:
        path = path / query["status"][0]
    return root / path / "index.html"


def render_site(client: TestClient, output: Path, state: str):
    remaining = deque(["/"])
    visited = set()
    while remaining:
        route = remaining.popleft()
        if route in visited:
            continue
        visited.add(route)
        response = client.get(route)
        response.raise_for_status()
        current = page_file(route, state)
        destination = output / current
        destination.parent.mkdir(parents=True, exist_ok=True)
        if current.suffix != ".html":
            destination.write_bytes(response.content)
            continue

        document = html.document_fromstring(response.text)
        if document.xpath("//form[not(@data-sample-review) or @action or @method]"):
            raise ValueError(f"Public route {route} contains a server-only form")
        for node in document.xpath("//*[@href or @src]"):
            attr = "href" if "href" in node.attrib else "src"
            value = node.get(attr)
            if not value.startswith("/") or value.startswith("//"):
                continue
            target_route, fragment = urldefrag(value)
            if target_route.startswith("/_sample/"):
                _, _, target_state, *parts = target_route.split("/")
                target = page_file("/".join(parts), target_state)
            else:
                target = page_file(target_route, state)
                if target_route.startswith("/static/") or target_route == "/app.webmanifest":
                    if not (output / target).is_file():
                        raise FileNotFoundError(target)
                else:
                    remaining.append(target_route)

            relative = posixpath.relpath(target, current.parent)
            if target.name == "index.html":
                relative = posixpath.dirname(relative) + "/" if "/" in relative else "./"
            node.set(attr, relative + ("#" + fragment if fragment else ""))
        destination.write_bytes(html.tostring(document, encoding="utf-8", method="html", doctype="<!doctype html>"))
    return len(visited)


def build(output: Path):
    output.mkdir(parents=True, exist_ok=True)
    if any(output.iterdir()):
        raise ValueError(f"Choose an empty output directory: {output}")
    shutil.copytree(PROJECT_ROOT / "app" / "static", output / "static")
    manifest = {
        "id": "./", "name": "Particulars", "short_name": "Particulars",
        "description": "Review origin evidence in the fictional Bramhaven workspace.",
        "start_url": "./", "scope": "./", "display": "standalone",
        "background_color": "#181815", "theme_color": "#181815",
        "icons": [
            {"src": f"static/app-icon-{size}.png", "sizes": f"{size}x{size}",
             "type": "image/png", "purpose": purpose}
            for size, purpose in [(192, "any"), (512, "any maskable")]
        ],
    }
    (output / "app.webmanifest").write_text(json.dumps(manifest), encoding="utf-8")
    rules = json.loads((PROJECT_ROOT / "rules.json").read_text(encoding="utf-8"))
    steel_component = "RM-STL-HR-476"
    steel_url = f"/input/{steel_component}"
    with TemporaryDirectory() as scratch:
        # Never use an operator's configured vault, database or LLM in a public build.
        cfg = Config(vault_paths=[PROJECT_ROOT.parent / "mock_vault_FAKE_DATA"],
                     db_path=Path(scratch) / "seed.db")
        with closing(connect(cfg.db_path)) as conn:
            ingest(conn, cfg.vault_paths)
            extract_all(conn, cfg)
            reconcile(conn, cfg, rules)
            snapshot = run_calc(conn, cfg, rules)
            baseline = snapshot["rvc"]["transaction_value"]["floor"]
            steel_gain = next(e["ca_gain"] for e in snapshot["sensitivity"]
                              if e["component"] == steel_component)
            steel = conn.execute("SELECT evidence_json FROM inputs WHERE component_item=?",
                                 (steel_component,)).fetchone()
            current_steel = [e for e in json.loads(steel["evidence_json"])
                             if not e.get("historical") and not e.get("pending_check")]
            steel_sources = [
                next(e for e in current_steel if e["type"] == kind and e["country"] == country)
                for kind, country in [("origin", "CA"), ("mill", "US")]
            ]
            material = conn.execute("SELECT evidence_json FROM inputs WHERE component_item=?",
                                    ("HW-FST-KIT-M10",)).fetchone()
            origin, = [e for e in json.loads(material["evidence_json"]) if e["type"] == "origin"
                       and not e.get("historical") and not e.get("pending_check")]
        for state, action in (("proposed", None), ("approved", "approve"), ("confirmation", None)):
            sample = replace(cfg, db_path=Path(scratch) / (state + ".db"))
            shutil.copyfile(cfg.db_path, sample.db_path)
            invoice_url = f"/doc/{origin['doc_id']}?claim={origin['claim_id']}"
            demo = {"state": state, "claim_id": origin["claim_id"], "baseline": baseline,
                    "invoice_url": invoice_url, "steel_url": steel_url,
                    "steel_component": steel_component, "steel_gain": steel_gain,
                    "steel_sources": steel_sources}
            with TestClient(create_app(sample, public_demo=demo), follow_redirects=False) as client:
                if action:
                    result = client.post(f"/claim/{origin['claim_id']}/{action}")
                    if result.status_code != 303:
                        raise RuntimeError(f"Could not generate the {state} review")
                    demo["approved_floor"] = client.get("/export/latest/json").json()[
                        "rvc_snapshot"]["rvc"]["transaction_value"]["floor"]
                count = render_site(client, output, state)
                print(f"{state}: {count} pages and downloads")

    # Keep the complete review flow available offline, including its cited sources.
    # Other documents are cached when visited.
    routes = ["/", steel_url, invoice_url, "/flags", "/flags?status=all", "/worksheet", "/export",
              "/export/latest/json", "/export/latest/csv"]
    routes.extend(f"/doc/{e['doc_id']}?claim={e['claim_id']}" for e in steel_sources)
    paths = {page_file(route, state) for route in routes
             for state in ("proposed", "approved", "confirmation")}
    paths.update(PurePosixPath(path) for path in [
        "app.webmanifest", "static/sample.js", "static/workspace.js", "static/style.css",
        "static/intro.css", "static/mark.svg", "static/app-icon-192.png", "static/app-icon-512.png",
        "static/images/bracket-study.webp", "static/vendor/tabler.svg",
        "static/vendor/inter-display-latin.woff2",
    ])
    urls = [str(path.parent) + "/" if path.name == "index.html" else str(path)
            for path in sorted(paths)]
    worker = (PROJECT_ROOT / "app" / "service-worker.js").read_bytes()
    digest = hashlib.sha256(worker)
    for path in sorted(file for file in output.rglob("*") if file.is_file()):
        digest.update(path.relative_to(output).as_posix().encode())
        digest.update(path.read_bytes())
    (output / "service-worker.js").write_bytes(
        f"const RELEASE = {json.dumps(digest.hexdigest()[:12])};\n"
        f"const CORE = {json.dumps(urls)};\n".encode() + worker
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path, help="empty destination for the Pages artifact")
    build(parser.parse_args().output)
