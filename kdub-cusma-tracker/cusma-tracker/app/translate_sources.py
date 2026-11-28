"""Generate bilingual reading copies using local Argos OPUS-MT models."""
import argparse
from collections import defaultdict
from contextlib import closing
from html import unescape
import json
from pathlib import Path
import re
import sqlite3
from tempfile import NamedTemporaryFile

from .readings import fingerprint

# Keep identifiers, amounts, addresses, and table separators literal. Translate the
# surrounding prose. A sketched or corrupted identifier is still a source identifier.
LITERAL = re.compile(
    r"(\r?\n|[ \t]*[|·][ \t]*|\t+| {2,}|https?://[^\s|]+|[\w.+-]+@[\w.-]+"
    r"|(?<!\w)[\w./-]*\d[\w.,:/%-]*|\b[A-Z]{2,6}\b|[$€£%]"
    r"|(?<!\w)[\w-]+\.(?:pdf|txt|docx|xlsx|csv|eml)\b)", re.UNICODE)
WORD = re.compile(r"[^\W\d_]{2,}", re.UNICODE)
NAMES = re.compile(r"\b(?:Inc|Ltd|GmbH|LLC|Corp|Ltée)\b", re.I)
ADDRESS = re.compile(r"\b(?:Avenue|Street|Road|boulevard|rue|Parkway|Drive)\b", re.I)
EDGES = re.compile(r"^([^\w]*)(.*?)([^\w]*)$", re.DOTALL)
CHUNKS = re.compile(r".{1,260}(?:\s+|$)|.{1,260}", re.DOTALL)


def split_source(source, literal):
    for line in source.splitlines(keepends=True):
        if (NAMES.search(line) or ADDRESS.search(line) or "|" in line
                or "@" in line or line.lstrip().startswith(("http://", "https://"))):
            yield True, line
            continue
        for index, piece in enumerate(literal.split(line)):
            yield bool(index % 2), piece


def texts_from_db(connection):
    documents = connection.execute(
        "SELECT id,meta_json FROM docs WHERE duplicate_of IS NULL"
        " AND kind NOT IN ('csv','xlsx','manifest') ORDER BY id")
    pages = set()
    for doc_id, metadata in documents:
        meta = json.loads(metadata or "{}")
        if meta.get("sensitive"):
            continue
        pages.update(page for page in meta.get("pages", []) if page.strip())
        pages.update(quote for quote, in connection.execute(
            "SELECT quote FROM claims WHERE doc_id=? AND quote IS NOT NULL", (doc_id,))
            if quote.strip())
    # Material names appear in the bill of materials, evidence requests and worksheets.
    labels = connection.execute(
        "SELECT description FROM inputs UNION SELECT description FROM hs_suggestions"
        " UNION SELECT value FROM active_claims WHERE predicate IN ('demand_cusma','demand_dpp')")
    pages.update(label for label, in labels if label and label.strip())
    return pages


def translate(texts, models, suppliers):
    import ctranslate2
    import sentencepiece
    from lingua import Language, LanguageDetectorBuilder

    detector = LanguageDetectorBuilder.from_languages(Language.FRENCH, Language.ENGLISH).build()
    # Match entire supplier names before protecting their individual tokens.
    names = sorted({s.strip() for s in suppliers if s and len(s.strip()) >= 4}, key=len, reverse=True)
    patterns = [f"(?i:{re.escape(name)})" for name in names]
    literal = re.compile("(" + "|".join([*patterns, LITERAL.pattern[1:-1]]) + ")")
    layouts = {}
    segments = defaultdict(dict)
    for source in sorted(texts):
        language = detector.detect_language_of(source[:2500])
        parts = []
        for protected, part in split_source(source, literal):
            if protected or not WORD.search(part):
                parts.append(part)
                continue
            for chunk in CHUNKS.findall(part):
                leading, body, trailing = EDGES.match(chunk).groups()
                if not WORD.search(body):
                    parts.append(chunk)
                    continue
                scores = detector.compute_language_confidence_values(body)
                detected = scores[0].language if scores[0].value >= 0.68 else language
                if detected is None:
                    parts.append(chunk)
                    continue
                src = "fr" if detected == Language.FRENCH else "en"
                segments[src][body] = body
                parts.extend((leading, (src, body), trailing))
        layouts[fingerprint(source)] = parts

    for src, dst in (("fr", "en"), ("en", "fr")):
        work = segments[src]
        if not work:
            continue
        folder = models / f"translate-{src}_{dst}-1_9"
        tokenizer = sentencepiece.SentencePieceProcessor(model_file=str(folder / "sentencepiece.model"))
        engine = ctranslate2.Translator(str(folder / "model"), device="cpu", compute_type="int8",
                                        inter_threads=1, intra_threads=4)
        originals = sorted(work, key=len)
        print(f"{src} -> {dst}: {len(originals)} unique passages", flush=True)
        for i in range(0, len(originals), 48):
            batch = originals[i:i+48]
            tokens = tokenizer.encode(batch, out_type=str)
            outputs = engine.translate_batch(tokens, beam_size=2, max_decoding_length=340,
                                             disable_unk=True, repetition_penalty=1.1)
            for original, output in zip(batch, outputs):
                translated = "".join(output.hypotheses[0]).replace("▁", " ").strip()
                translated = unescape(re.sub(r"&\s*#\s*(\d+)\s*;", r"&#\1;", translated))
                work[original] = translated if translated and not re.search(r"\d|[@<>]", translated) else original

    catalog = {}
    for key, parts in layouts.items():
        entry = {}
        for src, dst in (("fr", "en"), ("en", "fr")):
            if any(isinstance(p, tuple) and p[0] == src and segments[src][p[1]] != p[1] for p in parts):
                entry[dst] = "".join(
                    part if isinstance(part, str) else
                    segments[src][part[1]] if part[0] == src else part[1] for part in parts)
        if entry:
            catalog[key] = entry
    return catalog


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--models", type=Path, required=True)
    parser.add_argument("--db", type=Path, required=True)
    args = parser.parse_args()
    db = args.db.resolve(strict=True)
    with closing(sqlite3.connect(db.as_uri() + "?mode=ro", uri=True)) as connection:
        texts = texts_from_db(connection)
        suppliers = [name for name, in connection.execute("SELECT name FROM suppliers")]
    destination = db.with_suffix(".readings.json")
    output = translate(texts, args.models, suppliers)
    with NamedTemporaryFile(mode="w", encoding="utf-8", dir=destination.parent,
                            delete=False, suffix=".tmp") as temp:
        json.dump(output, temp, ensure_ascii=False, sort_keys=True)
    Path(temp.name).replace(destination)
    print(f"Saved {len(output)} reading entries.", flush=True)


if __name__ == "__main__":
    main()
