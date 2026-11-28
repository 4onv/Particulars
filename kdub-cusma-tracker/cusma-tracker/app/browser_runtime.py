"""Build the self-hosted browser importer from locked artifacts and first-party source."""
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
import json
from pathlib import Path
import shutil
import sys
from tempfile import NamedTemporaryFile
from time import sleep
from urllib.error import URLError
from urllib.request import Request, urlopen
from zipfile import ZIP_DEFLATED, ZipFile


APP = Path(__file__).resolve().parent
LOCK = APP / "browser_runtime.lock.json"
MODULES = (
    "__init__", "archive", "bom_tables", "browser_analysis", "browser_ocr", "browser_routes", "calc", "config",
    "countries", "country_report", "db", "evidence", "evidence_assistant", "export", "extract",
    "ingest", "llm", "readers", "readings", "reconcile", "server", "static_render", "supplier_tables",
)


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def locked_artifact(spec, output, cache):
    name, expected = spec["name"], spec["sha256"]
    destination = output / name
    destination.parent.mkdir(parents=True, exist_ok=True)
    if destination.is_file() and digest(destination) == expected:
        return
    cached = cache / expected
    if not cached.is_file() or digest(cached) != expected:
        for attempt in range(3):
            with NamedTemporaryFile(dir=cache, delete=False) as tmp:
                scratch = Path(tmp.name)
            try:
                request = Request(spec["url"], headers={"User-Agent": "Particulars browser-runtime builder"})
                with urlopen(request, timeout=60) as src, scratch.open("wb") as out:
                    shutil.copyfileobj(src, out)
                if digest(scratch) != expected:
                    raise ValueError(f"Incorrect SHA-256 for {name}")
                scratch.replace(cached)
                break
            except (URLError, TimeoutError):
                if attempt == 2:
                    raise
                sleep(attempt + 1)
            finally:
                scratch.unlink(missing_ok=True)
    shutil.copyfile(cached, destination)


def build_runtime(output: Path):
    output = Path(output)
    output.mkdir(parents=True, exist_ok=True)
    cache = Path.home() / ".cache" / "particulars" / "browser-runtime"
    cache.mkdir(parents=True, exist_ok=True)
    lock = json.loads(LOCK.read_text(encoding="utf-8"))
    with ThreadPoolExecutor(max_workers=6) as pool:
        list(pool.map(lambda item: locked_artifact(item, output, cache), lock["files"]))

    # An explicit source inventory keeps vaults, databases, local settings and secrets
    # outside the release regardless of the working directory used by the builder.
    sources = [APP / f"{module}.py" for module in MODULES]
    sources += list((APP / "templates").glob("*.html"))
    sources += [APP / "country_names.json", APP / "sample_readings.json"]
    site = APP.parent.parent
    sources.append(site / "fixtures" / "public-workspaces.json")
    with ZipFile(output / "particulars.zip", "w", compression=ZIP_DEFLATED) as archive:
        for src in sorted(sources):
            archive.write(src, src.relative_to(site).as_posix())
    versions = {"static/" + p.relative_to(APP / "static").as_posix(): digest(p)[:12]
                for p in (APP / "static").rglob("*") if p.suffix in (".js", ".css")}
    manifest = {"pyodide": lock["pyodide"], "packages": lock["packages"],
                "engine_version": digest(output / "particulars.zip")[:12],
                "python_wheels": [f["name"] for f in lock["files"] if f.get("pure")],
                "asset_versions": versions}
    (output / "runtime.json").write_text(json.dumps(manifest, separators=(",", ":")), encoding="utf-8")


if __name__ == "__main__":
    build_runtime(Path(sys.argv[1]))
