"""Per-file-kind text readers with graceful degradation.

A missing optional dependency (pdfplumber, openpyxl, python-docx, pytesseract)
raises ReaderUnavailable - the document is ingested with a 'skipped' note and
the pipeline continues. Nothing here ever invents content.
"""
from __future__ import annotations

import csv
import email
import io
import re
from functools import lru_cache
from pathlib import Path

OCR_MARKER = "[Local OCR transcription]"

class ReaderUnavailable(Exception):
    """Optional dependency or external binary is missing."""

class ReaderFailed(Exception):
    """Reader attempted but failed (binary/encoding problems)."""


EXTENSION_KINDS = {
    ".txt": "txt", ".md": "txt", ".log": "txt",
    ".csv": "csv", ".tsv": "csv",
    ".eml": "eml",
    ".pdf": "pdf",
    ".xlsx": "xlsx", ".xls": "xlsx",
    ".docx": "docx",
    ".jpg": "img", ".jpeg": "img", ".png": "img", ".tif": "img", ".tiff": "img",
}


def detect_kind(path: Path) -> str:
    name = path.name.lower()
    if name.endswith(".eml.txt"):
        return "eml"
    if name == "manifest.csv":
        return "manifest"
    if name.startswith("_readme") or name.startswith("readme"):
        return "readme"
    return EXTENSION_KINDS.get(path.suffix.lower(), "txt")


_FRENCH_MARKERS = ("d'origine", "d'0rigine", "facture", "payer?", "é", "è", "ç", "à la-confidence",
                   "pays d'origine", "date d'émission")
_ENGLISH_MARKERS = ("country of origin", "invoice", "date:", "total:", "terms:")


def detect_language(text: str) -> str:
    t = text.lower()
    if re.search(r"\b(?:pa[ií]s de (?:origen|fabricaci[oó]n)|factura|lista de materiales|"
                 r"n[uú]mero de (?:pieza|parte)|(?:hech[oa]|fabricad[oa]) en)\b", t):
        return "es"
    fr = sum(1 for m in _FRENCH_MARKERS if m in t)
    en = sum(1 for m in _ENGLISH_MARKERS if m in t)
    if fr and en and fr >= en:
        return "mixed"
    if fr:
        return "fr"
    if en:
        return "en"
    return "unknown"


def _read_txt(path: Path) -> list[str]:
    try:
        text = path.read_text(encoding="utf-8")
    except UnicodeDecodeError:
        text = path.read_text(encoding="utf-8", errors="replace")
    return [text]


def _read_eml(path: Path) -> list[str]:
    raw = path.read_text(encoding="utf-8", errors="replace")
    try:
        msg = email.message_from_string(raw)
        head = ""
        for k in ("From", "To", "Cc", "Subject", "Date"):
            if msg.get(k):
                head += f"{k}: {msg.get(k)}\n"
        body = ""
        if msg.is_multipart():
            for part in msg.walk():
                if part.get_content_type() == "text/plain" and not body:
                    payload = part.get_payload(decode=True)
                    if payload:
                        body = payload.decode("utf-8", errors="replace")
        else:
            payload = msg.get_payload(decode=True)
            if payload:
                body = payload.decode("utf-8", errors="replace")
        return [head + "\n" + (body or raw)]
    except Exception:
        return [raw]


def _read_pdf(path: Path) -> list[str]:
    try:
        import pdfplumber  # type: ignore
    except ImportError as exc:
        try:
            from pypdf import PdfReader
        except ImportError:
            raise ReaderUnavailable("PDF text reader not installed") from exc
        # The WebAssembly worker uses pypdf's text layer. Preserve line-item
        # columns where the PDF contains positioned glyphs.
        return [page.extract_text(extraction_mode="layout") or "" for page in PdfReader(path).pages]
    pages = []
    with pdfplumber.open(str(path)) as pdf:
        for page in pdf.pages:
            text = page.extract_text() or ""
            if not text.strip() and page.images:
                try:
                    text = _ocr_text(page.to_image(resolution=165).original)
                    if text.strip():
                        text = OCR_MARKER + "\n" + text
                except ReaderUnavailable:
                    pass
            pages.append(text)
    return pages


def _read_xlsx(path: Path) -> list[str]:
    try:
        from openpyxl import load_workbook  # type: ignore
    except ImportError as exc:
        raise ReaderUnavailable("openpyxl not installed") from exc
    wb = load_workbook(str(path), data_only=True, read_only=True)
    parts = []
    for sheet in wb.worksheets:
        buf = io.StringIO(newline="")
        buf.write(f"### Sheet: {sheet.title}\n")
        writer = csv.writer(buf, lineterminator="\n")
        for row in sheet.iter_rows(values_only=True):
            if any(c is not None for c in row):
                writer.writerow(row)
        parts.append(buf.getvalue().rstrip("\n"))
    wb.close()
    return parts


def _read_docx(path: Path) -> list[str]:
    try:
        import docx  # type: ignore
    except ImportError as exc:
        raise ReaderUnavailable("python-docx not installed") from exc
    d = docx.Document(str(path))
    return ["\n".join([p.text for p in d.paragraphs] + [
        " | ".join(c.text for c in row.cells) for table in d.tables for row in table.rows])]


@lru_cache(maxsize=1)
def _ocr_engine():
    from rapidocr_onnxruntime import RapidOCR
    return RapidOCR(intra_op_num_threads=2, inter_op_num_threads=1)


def _ocr_text(image):
    try:
        engine = _ocr_engine()
    except ImportError:
        try:
            import pytesseract
        except ImportError as exc:
            raise ReaderUnavailable("No local OCR engine installed") from exc
        available = set(pytesseract.get_languages(config=""))
        languages = "+".join(code for code in ("eng", "fra", "spa") if code in available)
        if not languages:
            raise ReaderUnavailable("Install English, French or Spanish Tesseract language data")
        return pytesseract.image_to_string(image, lang=languages)
    words, _ = engine(image)
    return "\n".join(line[1] for line in (words or []))


def _read_img(path: Path) -> list[str]:
    try:
        from PIL import Image
        with Image.open(path) as img:
            text = _ocr_text(img.convert("RGB"))
            return [OCR_MARKER + "\n" + text if text.strip() else ""]
    except (ImportError, ReaderUnavailable) as exc:
        raise ReaderUnavailable("No local OCR engine installed") from exc
    except Exception as exc:
        raise ReaderFailed(f"OCR failed: {exc}") from exc


READERS = {
    "txt": _read_txt,
    "csv": _read_txt,
    "eml": _read_eml,
    "pdf": _read_pdf,
    "xlsx": _read_xlsx,
    "docx": _read_docx,
    "img": _read_img,
}


def read_document(path: Path, kind: str) -> tuple[list[str], str]:
    """Returns (pages, language). pages may be empty on failure."""
    reader = READERS.get(kind, _read_txt)
    try:
        pages = reader(path)
    except (ReaderUnavailable, ReaderFailed):
        raise
    except Exception as exc:
        raise ReaderFailed(f"{kind} reader: {type(exc).__name__}") from exc
    if not pages:
        raise ReaderFailed("reader produced no pages")
    language = detect_language("\n".join(pages))
    return pages, language
