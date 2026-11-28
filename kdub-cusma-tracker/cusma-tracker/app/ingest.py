"""Vault ingestion: walk folders, hash every file, detect duplicates and
sensitive files, store page text. Duplicate detection is byte-exact (SHA-256).

Sensitive files (filename hints like DO_NOT_SHARE) are recorded but their
CONTENT IS NEVER READ - quarantined at ingest, never extracted.

If a hinted file (copy/scan) was ingested first and the clean original shows up
later, roles are swapped so the clean file becomes canonical.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

from . import readers
from .db import audit, now


SENSITIVE_FILENAME_PATTERNS = ("do_not_share", "personal_info", "hr_contacts", "payroll")
HINT_PATTERNS = {
    "ocr": ("ocr",),
    "scan": ("scan", "img_", "photo", "scan000"),
    "copy": ("copy",),
}


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def _hints(name_lower: str) -> dict:
    hints = {}
    for hint, pats in HINT_PATTERNS.items():
        if any(p in name_lower for p in pats):
            hints[hint] = True
    return hints


def _is_sensitive(name_lower: str) -> bool:
    return any(p in name_lower for p in SENSITIVE_FILENAME_PATTERNS)


def ingest(conn, vault_paths, actor: str = "cli", *, progress=None) -> dict:
    stats = {"docs": 0, "duplicates": 0, "sensitive": 0, "unchanged": 0, "unavailable": 0, "failed": 0}
    for vault in vault_paths:
        vault = Path(vault)
        if not vault.exists():
            continue
        files = sorted(p for p in vault.rglob("*") if p.is_file())
        for index, f in enumerate(files, 1):
            if progress:
                progress("index", index, len(files))
            digest = _sha256_file(f)
            if conn.execute("SELECT 1 FROM docs WHERE abs_path = ? AND sha256 = ?",
                            (str(f), digest)).fetchone():
                stats["unchanged"] += 1
                continue
            name_lower = f.name.lower()
            new_hints = _hints(name_lower)
            sensitive = _is_sensitive(name_lower)

            existing = conn.execute(
                "SELECT id FROM docs WHERE sha256 = ? AND duplicate_of IS NULL LIMIT 1", (digest,)
            ).fetchone()
            swap_old_id = None
            if existing:
                existing_id = existing["id"]
                ex_row = conn.execute(
                    "SELECT meta_json FROM docs WHERE id = ?", (existing_id,)).fetchone()
                try:
                    ex_meta = json.loads(ex_row["meta_json"] or "{}") or {}
                except Exception:
                    ex_meta = {}
                if ex_meta.get("hints") and not new_hints:
                    # stored copy has copy/scan hints; this clean file is the
                    # better canonical: insert it WITH content, then demote the
                    # old one to duplicate.
                    swap_old_id = existing_id
                else:
                    conn.execute(
                        "INSERT INTO docs (path, abs_path, sha256, kind, language, pages,"
                        " size_bytes, duplicate_of, ingested_at, meta_json)"
                        " VALUES (?, ?, ?, ?, NULL, 0, ?, ?, ?, ?)",
                        (str(f.relative_to(vault)), str(f), digest,
                         readers.detect_kind(f), f.stat().st_size, existing_id, now(),
                         json.dumps({"vault": str(vault), "duplicate": True,
                                     "hints": new_hints}, ensure_ascii=False)))
                    stats["duplicates"] += 1
                    continue

            kind = readers.detect_kind(f)
            meta = {"vault": str(vault), "hints": new_hints}

            if sensitive:
                meta["sensitive"] = True
                meta["note"] = "quarantined at ingest; content never read"
                pages, language = [], "withheld"
                stats["sensitive"] += 1
            else:
                try:
                    pages, language = readers.read_document(f, kind)
                    meta["pages"] = pages
                except readers.ReaderUnavailable as exc:
                    pages, language = [], "unknown"
                    meta["skipped"] = f"dependency missing: {exc}"
                    stats["unavailable"] += 1
                except readers.ReaderFailed as exc:
                    pages, language = [], "unknown"
                    meta["error"] = str(exc)
                    stats["failed"] += 1

            cur = conn.execute(
                "INSERT INTO docs (path, abs_path, sha256, kind, language, pages, size_bytes,"
                " duplicate_of, ingested_at, meta_json)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, NULL, ?, ?)",
                (str(f.relative_to(vault)), str(f), digest, kind, language,
                 len(pages) or 0, f.stat().st_size, now(),
                 json.dumps(meta, ensure_ascii=False)),
            )
            stats["docs"] += 1
            if swap_old_id is not None:
                conn.execute("UPDATE docs SET duplicate_of = ? WHERE id = ?",
                             (cur.lastrowid, swap_old_id))
                stats["duplicates"] += 1
    for k, v in stats.items():
        audit(conn, actor, f"ingest:{k}", "batch", ", ".join(map(str, vault_paths)), None, {"count": v})
    conn.commit()
    return stats
