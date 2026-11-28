"""Analyze a visitor's ZIP on the worker filesystem. No external model or HTTP client."""
import csv
import hashlib
import json
from contextlib import closing
from pathlib import Path, PurePosixPath
import shutil
from tempfile import TemporaryDirectory
from zipfile import BadZipFile, ZipFile

from .archive import SNAPSHOT_ENTRY, unpack_vault
from .bom_tables import inspect_bom_tables, validate_columns
from .browser_routes import SnapshotClient
from . import browser_ocr
from .calc import run_calc
from .config import Config, PROJECT_ROOT
from .db import connect
from .extract import extract_all
from .ingest import ingest
from .reconcile import reconcile
from .server import create_app
from .static_render import render_site


# Kept only inside the worker during a single file-picker interaction. A retry
# after selecting a product or editing column mappings can reuse expensive reads.
_prepared = None


def ocr_image(doc_id, page):
    return browser_ocr.image_bytes(_prepared[2].db_path, doc_id, page)


def save_ocr_results(results):
    return browser_ocr.save(_prepared[2].db_path, results)


def _profile(root, options):
    config_path = root / "config.json"
    raw = {}
    if config_path.is_file():
        candidate = json.loads(config_path.read_text(encoding="utf-8-sig"))
        if isinstance(candidate, dict):
            raw = candidate
    result = {}
    for field, key in (("workspace_name", "name"), ("product_line", "product")):
        value = options.get(key) or raw.get(field) or ""
        if not isinstance(value, str) or len(value) > 300:
            raise ValueError(f"Invalid workspace field {field}.")
        result[key] = value.strip()
    for key in ("bom_columns", "supplier_aliases"):
        combined = {}
        for value in (raw.get(key, {}), options.get(key, {})):
            if not isinstance(value, dict) or len(value) > 256 or not all(
                    isinstance(k, str) and isinstance(v, str) and len(k) <= 300 and len(v) <= 300
                    for k, v in value.items()):
                raise ValueError(f"Invalid workspace field {key}.")
            combined.update(value)
        result[key] = combined
    validate_columns(result["bom_columns"])
    return result


def _prepare(archive, options, progress):
    global _prepared
    with archive.open("rb") as content:
        digest = hashlib.file_digest(content, "sha256").hexdigest()
    if _prepared and _prepared[0] == digest:
        return _prepared[1:]
    if _prepared:
        _prepared[1].cleanup()
        _prepared = None
    temp = TemporaryDirectory(prefix="particulars-")
    try:
        scratch = Path(temp.name)
        room = scratch / "import"
        progress("unpack", 0, 0)
        unpack_vault(archive, room)
        if not room.is_dir():
            raise ValueError("The ZIP has no files.")
        root = room
        while not (root / "config.json").is_file():
            children = list(root.iterdir())
            if len(children) != 1 or not children[0].is_dir():
                break
            root = children[0]
        has_profile = (root / "config.json").is_file()
        vault = root / "vault" if has_profile and (root / "vault").is_dir() else room
        profile = _profile(root, options)
        # Paths, extraction endpoints, rules and executable settings from the
        # archive cannot configure this worker. Only in-vault public labels and
        # readings can annotate the corresponding exact captured source.
        if has_profile and vault != room:
            for suffix in ("labels", "readings"):
                file = root / f"tracker.{suffix}.json"
                if file.is_file():
                    shutil.copyfile(file, scratch / file.name)
        cfg = Config(vault_paths=[vault], db_path=scratch / "tracker.db", workspace_name=profile["name"])
        with closing(connect(cfg.db_path)) as conn:
            ingest(conn, cfg.vault_paths, progress=progress)
        _prepared = (digest, temp, cfg, root)
        return _prepared[1:]
    except BaseException:
        temp.cleanup()
        raise


def _mapping_error(conn, columns):
    """Explain recognized table problems and offer source headings for a custom mapping."""
    likely, other, issues = [], [], []
    for d in conn.execute("SELECT * FROM docs WHERE kind IN ('csv','xlsx') AND duplicate_of IS NULL"):
        pages = json.loads(d["meta_json"] or "{}").get("pages") or []
        for table in inspect_bom_tables(d, pages, columns):
            likely.extend(c["header"] for c in table["columns"])
            for en, fr, es in zip(table["issues"], table["issues_fr"], table["issues_es"]):
                if len(issues) < 3:
                    name = d["path"].replace("\\", "/").rsplit("/", 1)[-1]
                    issues.append({"file": name, "page": table["page"], "en": en, "fr": fr, "es": es})
        for page in pages:
            for line in page.splitlines()[:8]:
                if line.startswith("### ") or not line.strip():
                    continue
                delimiter = max(",;\t", key=line.count)
                if line.count(delimiter) < 1:
                    continue
                try:
                    fields = next(csv.reader([line], delimiter=delimiter), [])
                except csv.Error:
                    continue
                if any(any(c.isalpha() for c in f) for f in fields):
                    other.extend(f.strip() for f in fields)
                    break
    return {"type": "error", "code": "mapping_required", "issues": issues,
            "headers": list(dict.fromkeys(c for c in likely + other if c and len(c) <= 130))[:180],
            "message": "No usable bill of materials was identified."}


def analyze_archive(archive_path, options=None, progress=None):
    """Return a renderable pack, a list of assembly IDs, or actionable import feedback."""
    options = options or {}
    progress = progress or (lambda stage, current, total: None)
    try:
        archive = Path(archive_path)
        with ZipFile(archive) as source:
            entries = source.infolist()
            if len(entries) > 10_000 or sum(e.file_size for e in entries) > 256 * 1024**2:
                raise ValueError("This ZIP exceeds the browser limit of 10,000 entries or 256 MiB expanded.")
            if len(entries) == 1 and entries[0].filename == SNAPSHOT_ENTRY:
                with source.open(entries[0]) as stream:
                    pack = json.load(stream)
                if not isinstance(pack, dict) or pack.get("format") != "particulars-workspace" or pack.get("version") != 1:
                    raise ValueError("The prepared workspace has an unsupported format.")
                return {"type": "done", "pack": pack}
        temp, cfg, root = _prepare(archive, options, progress)
        profile = _profile(root, options)
        cfg.workspace_name = profile["name"] or str(options.get("archive_name") or archive.stem)[:300]
        cfg.bom_columns = profile["bom_columns"]
        cfg.supplier_aliases = profile["supplier_aliases"]
        rules = {"regional_countries": ["CA", "MX", "US"]}
        with closing(connect(cfg.db_path)) as conn:
            if options.get("ocr"):
                return browser_ocr.plan(conn)
            extract_all(conn, cfg, progress=progress)
            products = [r[0] for r in conn.execute(
                "SELECT DISTINCT trim(value) FROM active_claims WHERE subject_type='bom_line'"
                " AND predicate='parent_item' AND trim(value)!='' ORDER BY 1")]
            if not products:
                return _mapping_error(conn, cfg.bom_columns)
            selected = profile["product"] or (products[0] if len(products) == 1 else None)
            if selected not in products:
                return {"type": "products", "products": products}
            cfg.product_line = selected
            progress("reconcile", 0, 0)
            reconcile(conn, cfg, rules)
            run_calc(conn, cfg, rules)
            documents = conn.execute("SELECT count(*) FROM docs").fetchone()[0]
            materials = conn.execute("SELECT count(*) FROM inputs WHERE product_line=?", (selected,)).fetchone()[0]
        workspaces = json.loads((PROJECT_ROOT.parent / "fixtures" / "public-workspaces.json").read_text(encoding="utf-8"))
        demo = {"state": "snapshot", "device_pack": True, "workspace_key": "device", "workspaces": workspaces}
        routes = create_app(cfg, public_demo=demo, rules=rules, snapshot_routes=True)
        assets = {PurePosixPath(path): version for path, version in options.get("asset_versions", {}).items()}
        with TemporaryDirectory(dir=temp.name) as dest:
            path = Path(dest)
            render_site(SnapshotClient(routes), path, demo, "draft", assets, browser=True, progress=progress)
            rendered = path / "device-workspace"
            files = {f.relative_to(rendered).as_posix(): f.read_text(encoding="utf-8")
                     for f in rendered.rglob("*") if f.is_file()}
        return {"type": "done", "pack": {"format": "particulars-workspace", "version": 1, "workspace": cfg.workspace_name,
                                         "product": selected, "materials": materials, "documents": documents, "files": files}}
    except BadZipFile as error:
        return {"type": "error", "code": "bad_zip", "message": str(error)}
    except (ValueError, OSError) as error:
        return {"type": "error", "code": "invalid_archive", "message": str(error)}
