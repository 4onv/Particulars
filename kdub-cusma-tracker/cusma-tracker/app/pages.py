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
    if path.parts[:1] == ("static",):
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
        if document.xpath("//form"):
            raise ValueError(f"Public route {route} contains a server-only form")
        for node in document.xpath("//*[@href or @src]"):
            attr = "href" if "href" in node.attrib else "src"
            value = node.get(attr)
            if not value.startswith("/") or value.startswith("//"):
                continue
            target_route, fragment = urldefrag(value)
            if target_route.startswith("/_sample/"):
                target = page_file("/", target_route.split("/")[2])
            else:
                target = page_file(target_route, state)
                if target_route.startswith("/static/"):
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
    rules = json.loads((PROJECT_ROOT / "rules.json").read_text(encoding="utf-8"))
    with TemporaryDirectory() as scratch:
        # Never use an operator's configured vault, database or LLM in a public build.
        cfg = Config(vault_paths=[PROJECT_ROOT.parent / "mock_vault_FAKE_DATA"],
                     db_path=Path(scratch) / "seed.db")
        with closing(connect(cfg.db_path)) as conn:
            ingest(conn, cfg.vault_paths)
            extract_all(conn, cfg)
            reconcile(conn, cfg, rules)
            baseline = run_calc(conn, cfg, rules)["rvc"]["transaction_value"]["floor"]
            material = conn.execute("SELECT evidence_json FROM inputs WHERE component_item=?",
                                    ("HW-FST-KIT-M10",)).fetchone()
            origin, = [e for e in json.loads(material["evidence_json"]) if e["type"] == "origin"
                       and not e.get("historical") and not e.get("pending_check")]
        for state, action in (("proposed", None), ("approved", "approve"), ("rejected", "reject")):
            sample = replace(cfg, db_path=Path(scratch) / (state + ".db"))
            shutil.copyfile(cfg.db_path, sample.db_path)
            demo = {"state": state, "claim_id": origin["claim_id"], "baseline": baseline,
                    "invoice_url": f"/doc/{origin['doc_id']}?claim={origin['claim_id']}"}
            with TestClient(create_app(sample, public_demo=demo), follow_redirects=False) as client:
                if action:
                    result = client.post(f"/claim/{origin['claim_id']}/{action}")
                    if result.status_code != 303:
                        raise RuntimeError(f"Could not generate the {state} review")
                count = render_site(client, output, state)
                print(f"{state}: {count} pages and downloads")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path, help="empty destination for the Pages artifact")
    build(parser.parse_args().output)
