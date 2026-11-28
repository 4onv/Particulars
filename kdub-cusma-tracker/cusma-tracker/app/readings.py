"""Read precomputed translations by exact source content; never change the evidence store."""
import hashlib
import json
from functools import lru_cache
from pathlib import Path

SAMPLE_READINGS = Path(__file__).with_name("sample_readings.json")


def fingerprint(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


@lru_cache(maxsize=6)
def _read(path, stamp):
    try:
        entries = json.loads(path.read_text(encoding="utf-8"))
        return entries if isinstance(entries, dict) else {}
    except (OSError, ValueError):
        return {}


def catalog(db_path, *, sample=False):
    path = SAMPLE_READINGS if sample else Path(db_path).with_suffix(".readings.json")
    return _catalog_at(path)


def _catalog_at(path):
    try:
        return _read(path, path.stat().st_mtime_ns)
    except OSError:
        return {}


def _translations(entry):
    if not isinstance(entry, dict):
        return {}
    return {lang: value for lang, value in entry.items()
            if lang in ("en", "fr", "es") and isinstance(value, str) and value.strip()}


def reading(catalog, text):
    return _translations(catalog.get(fingerprint(text))) if text else {}


def label_reader(db_path, *, sample):
    # Public labels ship in the bilingual interface; private labels stay beside the vault.
    reviewed = {} if sample else _catalog_at(Path(db_path).with_suffix(".labels.json"))
    generated = {} if sample else catalog(db_path)

    def lookup(text):
        overrides = _translations(reviewed.get(text))
        return (reading(generated, text) if generated else {}) | overrides

    return lookup
