"""Render interlinked snapshots from the same read routes on servers and in WebAssembly."""
from collections import deque
import json
from pathlib import Path, PurePosixPath
import posixpath
import re
from urllib.parse import parse_qs, urldefrag, urlsplit

from lxml import html

from .config import PROJECT_ROOT


REQUEST_PATH = "/evidence-request/PC-ISOPAD-40A"


def page_file(route: str, state: str, evidence_stage: str = "draft") -> PurePosixPath:
    parsed = urlsplit(route)
    path = PurePosixPath(parsed.path.lstrip("/"))
    if ".." in path.parts:
        raise ValueError(f"Invalid sample route {route}")
    if path.parts[:1] == ("static",):
        return path
    root = PurePosixPath(".") if state in ("proposed", "snapshot") else PurePosixPath("review", state)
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
    return PurePosixPath(".") if key == "avonbrook" else PurePosixPath("workspaces", key)


def render_site(client, output: Path, demo: dict, evidence_stage: str, asset_versions: dict, *, browser=False, progress=None):
    state = demo["state"]
    device = bool(demo.get("device_pack"))
    prefix = PurePosixPath("device-workspace") if device else workspace_root(demo["workspace_key"])
    remaining = deque(["/"])
    visited = set()
    while remaining:
        route = remaining.popleft()
        if route in visited:
            continue
        visited.add(route)
        if progress and (len(visited) == 1 or len(visited) % 10 == 0):
            progress("render", len(visited), len(visited) + len(set(remaining) - visited))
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
                    asset = PROJECT_ROOT / "app" / target if device else output / target
                    if not browser and not asset.is_file():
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
