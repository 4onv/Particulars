"""Read supported image-only pages locally for the optional browser OCR pass."""
from contextlib import closing
import json
from pathlib import Path
import struct

from .db import connect, kv_set
from .readers import detect_language, OCR_MARKER


MAX_PAGES = 64
MAX_BYTES = 12 * 1024 * 1024
MAX_PIXELS = 12_000_000


def plan(conn):
    """A single image is page 1. Preserve every PDF page's original index."""
    tasks = []
    total = 0
    for row in conn.execute("SELECT id, kind, path, size_bytes, meta_json FROM docs"
                            " WHERE duplicate_of IS NULL AND kind IN ('img','pdf')"
                            " ORDER BY CASE kind WHEN 'pdf' THEN 0 ELSE 1 END, id"):
        meta = json.loads(row["meta_json"] or "{}")
        if meta.get("sensitive"):
            continue
        pages = meta.get("pages") or [""]
        for page, text in enumerate(pages, 1):
            if text.strip():
                continue
            total += 1
            if len(tasks) >= MAX_PAGES or row["size_bytes"] > MAX_BYTES:
                continue
            if row["kind"] == "img" and Path(row["path"]).suffix.lower() not in (".jpeg", ".jpg", ".png"):
                continue
            tasks.append({"id": row["id"], "page": page})
    return {"type": "ocr", "tasks": tasks, "total": total}


def _dimensions(data):
    if data[:8] == b"\x89PNG\r\n\x1a\n" and data[12:16] == b"IHDR" and len(data) >= 24:
        return struct.unpack_from(">II", data, 16)
    if data[:2] != b"\xff\xd8":
        return 0, 0
    pos = 2
    while pos + 4 < len(data) and data[pos] == 255:
        pos += 1
        while pos < len(data) and data[pos] == 255:
            pos += 1
        if pos + 3 > len(data):
            break
        marker = data[pos]
        length = int.from_bytes(data[pos+1:pos+3], "big")
        if length < 2 or pos + length >= len(data) or marker in (0xD9, 0xDA):
            break
        if marker in (0xC0, 0xC1, 0xC2) and length >= 8:
            height, width = struct.unpack_from(">HH", data, pos+4)
            return width, height
        pos += 1 + length
    return 0, 0


def _scan_jpeg(path, page):
    from pypdf import PdfReader
    with path.open("rb") as stream:
        pdf = PdfReader(stream)
        if pdf.is_encrypted or page > len(pdf.pages):
            return b""
        source = pdf.pages[page-1]
        content = source.get_contents()
        if content is None or source.get("/Annots") or source.rotation:
            return b""
        ops = content.operations
        # Only a single image actually painted over the entire visible page.
        # Rendering is needed for overlays, masks, redactions and cropped content.
        if [op for _, op in ops] != [b"q", b"cm", b"Do", b"Q"]:
            return b""
        box = source.cropbox
        transform = (float(box.width), 0, 0, float(box.height), float(box.left), float(box.bottom))
        if len(ops[1][0]) != 6 or any(abs(float(a) - b) > .01 for a, b in zip(ops[1][0], transform)):
            return b""
        obj = source["/Resources"]["/XObject"][ops[2][0][0]]
        if obj.get("/Subtype") != "/Image" or obj.get("/Filter") != "/DCTDecode" or any(
                key in obj for key in ("/Mask", "/SMask", "/ImageMask", "/OC", "/Decode")):
            return b""
        return obj.get_data()


def image_bytes(db_path, doc_id, page):
    with closing(connect(db_path)) as conn:
        row = conn.execute("SELECT abs_path, kind, meta_json, size_bytes, duplicate_of FROM docs WHERE id=?",
                           (doc_id,)).fetchone()
    if not row or row["duplicate_of"] or page < 1 or row["size_bytes"] > MAX_BYTES:
        return b""
    meta = json.loads(row["meta_json"] or "{}")
    pages = meta.get("pages") or [""]
    if meta.get("sensitive") or page > len(pages) or pages[page-1].strip():
        return b""
    path = Path(row["abs_path"])
    if row["kind"] == "pdf":
        try:
            data = _scan_jpeg(path, page)
        except Exception:
            # Damaged, encrypted or unsupported PDFs keep their unreadable status.
            return b""
    elif row["kind"] == "img" and page == 1:
        data = path.read_bytes()
    else:
        return b""
    if len(data) > MAX_BYTES:
        return b""
    width, height = _dimensions(data)
    return data if 0 < width * height <= MAX_PIXELS and max(width, height) <= 8192 else b""


def save(db_path, results):
    """Shared marker makes OCR citations low-confidence. Never replace selectable text."""
    with closing(connect(db_path)) as conn:
        eligible = plan(conn)
        allowed = {(task["id"], task["page"]) for task in eligible["tasks"]}
        counts = {"total": eligible["total"], "read": 0, "blank": 0, "failed": 0, "timed_out": 0, "skipped": 0}
        for result in results:
            doc_id, page = result["id"], result["page"]
            if (doc_id, page) not in allowed:
                continue
            allowed.remove((doc_id, page))
            state = result["state"]
            if state not in ("read", "blank", "failed", "timed_out", "skipped"):
                continue
            if state == "read":
                row = conn.execute("SELECT meta_json FROM docs WHERE id=?", (doc_id,)).fetchone()
                meta = json.loads(row["meta_json"] or "{}")
                pages = meta.get("pages") or [""]
                text = result.get("text", "").strip()
                if not text:
                    state = "blank"
                else:
                    pages[page-1] = OCR_MARKER + "\n" + text[:60_000]
                    meta["pages"] = pages
                    meta.setdefault("browser_ocr_pages", []).append(page)
                    meta.pop("skipped", None)
                    meta.pop("error", None)
                    conn.execute("UPDATE docs SET meta_json=?, pages=?, language=? WHERE id=?",
                                 (json.dumps(meta, ensure_ascii=False), len(pages), detect_language("\n".join(pages)), doc_id))
            counts[state] += 1
        counts["skipped"] = counts["total"] - sum(counts[s] for s in ("read", "blank", "failed", "timed_out"))
        kv_set(conn, "browser_ocr_report", json.dumps(counts), commit=False)
        conn.commit()
        return counts
