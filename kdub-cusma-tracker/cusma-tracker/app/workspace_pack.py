"""Create a read-only workspace for the browser from a local database or source ZIP."""
from __future__ import annotations

import argparse
from contextlib import closing
from dataclasses import replace
import gzip
import json
import os
from pathlib import Path
import shutil
import sqlite3
from tempfile import NamedTemporaryFile, TemporaryDirectory
from zipfile import ZIP_DEFLATED, ZipFile

from fastapi.testclient import TestClient

from .archive import SNAPSHOT_ENTRY, unpack_vault
from .calc import run_calc
from .config import Config, load_config
from .db import connect
from .extract import extract_all
from .ingest import ingest
from .pages import PUBLIC_FIXTURES, asset_hashes, render_site
from .reconcile import reconcile
from .server import create_app


def read_existing(config: Path, scratch: Path):
    cfg = load_config(config)
    if not cfg.db_path.is_file():
        raise ValueError("Run the workspace pipeline before creating a pack from its configuration.")
    copy = scratch / "tracker.db"
    # Backup includes committed WAL data and fixes one consistent review state for every route.
    with closing(sqlite3.connect(cfg.db_path.as_uri() + "?mode=ro", uri=True)) as reader, closing(sqlite3.connect(copy)) as dest:
        reader.backup(dest)
    for suffix in (".labels.json", ".readings.json"):
        source = cfg.db_path.with_suffix(suffix)
        if source.is_file():
            shutil.copyfile(source, copy.with_suffix(suffix))
    rules = config.with_name("rules.json")
    return replace(cfg, db_path=copy), json.loads(rules.read_text(encoding="utf-8")) if rules.is_file() else {}


def read_archive(archive: Path, product: str | None, name: str | None, scratch: Path):
    vault = scratch / "vault"
    unpack_vault(archive, vault)
    settings = {}
    rules = {"regional_countries": ["CA", "MX", "US"]}
    # Portable workspaces put reviewed settings alongside their vault; local paths,
    # server options and language-model credentials in an archive are never used.
    if (vault / "config.json").is_file() and (vault / "vault").is_dir():
        settings = json.loads((vault / "config.json").read_text(encoding="utf-8-sig"))
        if not isinstance(settings, dict):
            raise ValueError("The workspace configuration must be a JSON object.")
        if (vault / "rules.json").is_file():
            rules = json.loads((vault / "rules.json").read_text(encoding="utf-8-sig"))
            if not isinstance(rules, dict):
                raise ValueError("The workspace rules must be a JSON object.")
        for filename in ("tracker.labels.json", "tracker.readings.json"):
            if (vault / filename).is_file():
                shutil.copyfile(vault / filename, scratch / filename)
        vault = vault / "vault"
    product = product or settings.get("product_line")
    cfg = Config(vault_paths=[vault], db_path=scratch / "tracker.db", product_line=product or "",
                 workspace_name=name or settings.get("workspace_name") or archive.stem,
                 bom_columns=settings.get("bom_columns", {}))
    with closing(connect(cfg.db_path)) as conn:
        ingest(conn, cfg.vault_paths)
        extract_all(conn, cfg)
        products = [r[0] for r in conn.execute("SELECT DISTINCT value FROM active_claims "
                    "WHERE subject_type='bom_line' AND predicate='parent_item' ORDER BY value") if r[0]]
        if not products:
            raise ValueError("No bill of materials was identified. Import the vault with a column mapping via --config.")
        if not product and len(products) == 1:
            cfg.product_line = products[0]
        elif product not in products:
            raise ValueError("Choose an assembly with --product. Available: " + ", ".join(products))
        reconcile(conn, cfg, rules)
    return cfg, rules


def build_pack(output: Path, *, config: Path | None = None, archive: Path | None = None,
               product: str | None = None, name: str | None = None):
    if archive and output.resolve() == archive.resolve():
        raise ValueError("Choose a different output path to keep the source ZIP.")
    with TemporaryDirectory() as temp:
        scratch = Path(temp)
        if config:
            cfg, rules = read_existing(config.resolve(strict=True), scratch)
        else:
            cfg, rules = read_archive(archive.resolve(strict=True), product, name, scratch)
        with closing(connect(cfg.db_path)) as conn:
            documents, = conn.execute("SELECT COUNT(*) FROM docs").fetchone()
            materials, = conn.execute("SELECT COUNT(*) FROM inputs WHERE product_line=?", (cfg.product_line,)).fetchone()
            if not materials:
                raise ValueError("No materials found for the configured assembly.")
            run_calc(conn, cfg, rules)
        workspaces = json.loads((PUBLIC_FIXTURES / "public-workspaces.json").read_text(encoding="utf-8"))
        demo = {"state": "snapshot", "device_pack": True, "workspace_key": "device", "workspaces": workspaces}
        site = scratch / "render"
        with TestClient(create_app(cfg, public_demo=demo, rules=rules)) as client:
            render_site(client, site, demo, "draft", asset_hashes())
        device = site / "device-workspace"
        pack = {"format": "particulars-workspace", "version": 1, "workspace": cfg.workspace_name or cfg.product_line, "product": cfg.product_line,
                "documents": documents, "materials": materials, "files": {
                    p.relative_to(device).as_posix(): p.read_text(encoding="utf-8")
                    for p in sorted(device.rglob("*")) if p.is_file()
                }}
        # Keep an earlier complete pack usable if rendering or writing the new one fails.
        output.parent.mkdir(parents=True, exist_ok=True)
        with NamedTemporaryFile(dir=output.parent, delete=False) as tmp:
            temporary = Path(tmp.name)
        try:
            if output.suffix.lower() == ".zip":
                with ZipFile(temporary, "w", compression=ZIP_DEFLATED) as compressed:
                    compressed.writestr(SNAPSHOT_ENTRY, json.dumps(pack, ensure_ascii=False, separators=(",", ":")).encode("utf-8"))
            else:
                with gzip.open(temporary, "wt", encoding="utf-8", compresslevel=6) as compressed:
                    json.dump(pack, compressed, ensure_ascii=False, separators=(",", ":"))
            os.replace(temporary, output)
        finally:
            temporary.unlink(missing_ok=True)
    return documents, materials


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--config", type=Path, help="an existing, ingested workspace configuration")
    source.add_argument("--archive", type=Path, help="a local source ZIP to ingest")
    parser.add_argument("--product", help="assembly identifier in the ZIP (automatic for a single assembly)")
    parser.add_argument("--name", help="workspace name for a source ZIP")
    parser.add_argument("--output", type=Path, required=True, help="browser-ready .zip file or legacy .particulars file")
    args = parser.parse_args()
    if args.config and (args.name or args.product):
        parser.error("--product and --name apply to --archive. Existing workspaces use their configuration.")
    if args.output.suffix.lower() not in (".zip", ".particulars"):
        parser.error("--output must end in .zip or .particulars")
    try:
        documents, materials = build_pack(**vars(args))
    except (ValueError, OSError) as error:
        parser.exit(2, f"{error}\n")
    print(f"{args.output}: {documents} documents, {materials} materials")


if __name__ == "__main__":
    main()
