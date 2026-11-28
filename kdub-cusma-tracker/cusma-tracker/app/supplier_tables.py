"""Read supplier invoice line items and mill certificates from extracted page text."""
import re

from .countries import normalize_country, strip_accents
from .llm import _claim


ITEM_HEADER = re.compile(r"^(?:item(?: code)?|part (?:no\.?|number)) +description +(?:qty|quantity)\b", re.I)
ITEM = re.compile(r"^([A-Z0-9]+(?:-[A-Z0-9]+)+)\s", re.I)
TOTAL = re.compile(r"^(?:subtotal|total|tax|terms|signature)\b", re.I)
HEAT = re.compile(r"\bheat\s*(?:(?:number|no\.?)\s*)?[#:]?\s*([A-Z0-9-]{4,20})\b", re.I)
ORIGIN_CELL = re.compile(r"\d\s+([A-Za-zÀ-ÿ. -]+)$")
MILL_COUNTRY = re.compile(
    r"^[ \t]*(?:melted and )?manufactured in(?:[ \t]*\n[ \t]*|[ \t]*)([^\n]+)$", re.I | re.M)


def _delimited_origins(lines):
    """DOCX table cells are separated by pipes. TSV exports retain their tabs."""
    part_labels = {"item code", "part no", "part number", "sku", "numero de piece", "reference article", "code article",
                   "numero de parte", "numero de pieza", "codigo de articulo", "codigo de componente"}
    origin_labels = {"country of origin", "pays d'origine", "country of manufacture", "pays de fabrication",
                     "pais de origen", "pais de fabricacion"}
    layout = None
    for line in lines:
        delimiter = "|" if "|" in line else "\t" if "\t" in line else None
        if not delimiter:
            layout = None
            continue
        cells = [s.strip() for s in line.split(delimiter)]
        headings = [strip_accents(s).lower().replace("’", "'").rstrip(".") for s in cells]
        part_cols = [i for i, h in enumerate(headings) if h in part_labels]
        origin_cols = [i for i, h in enumerate(headings) if h in origin_labels]
        if part_cols or origin_cols:
            layout = (delimiter, len(cells), part_cols[0], origin_cols[0]) if len(part_cols) == len(origin_cols) == 1 else None
            continue
        if not layout or layout[:2] != (delimiter, len(cells)):
            layout = None
            continue
        item, country = cells[layout[2]], normalize_country(cells[layout[3]])
        if country and re.fullmatch(r"[\w.-]{1,80}", item):
            yield item, country, line.strip()


def _invoice_rows(lines):
    """Stop at the invoice totals. Wrapped descriptions stay with their item code."""
    for pos, line in enumerate(lines):
        if not ITEM_HEADER.match(line.strip()):
            continue
        heading = line.strip()
        start = pos + 1
        if heading.lower().endswith("country of") and start < len(lines) and lines[start].strip().lower() == "origin":
            heading += " " + lines[start].strip()
            start += 1
        country_last = bool(re.search(r"\bcountry of origin$", heading, re.I))
        item, block = None, []
        for detail in lines[start:]:
            if TOTAL.match(detail.strip()):
                break
            match = ITEM.match(detail.strip())
            if match:
                if item:
                    yield item, block, country_last
                item, block = match[1], []
            if item:
                block.append(detail)
        if item:
            yield item, block, country_last
        break


def item_claims(doc, pages):
    for page_no, page in enumerate(pages, 1):
        if header := re.search(r"^\s*(invoice|facture|factura)\b", page, re.I | re.M):
            for item, country, quote in _delimited_origins(page.splitlines()):
                yield _claim(doc["id"], page_no, quote, "input", item, "invoice_item_country",
                             country, "country", language={"facture": "fr", "factura": "es"}.get(header[1].lower(), "en"),
                             note="part-specific invoice origin column")
            for item, lines, country_last in _invoice_rows(page.splitlines()):
                row = lines[0].strip()
                cell = ORIGIN_CELL.search(row) if country_last else None
                country = normalize_country(cell[1]) if cell else None
                if country:
                    yield _claim(doc["id"], page_no, row, "input", item, "invoice_item_country",
                                 country, "country", note="part-specific invoice origin column")
                block = "\n".join(lines)
                for heat in HEAT.finditer(block):
                    if any(c.isdigit() for c in heat[1]):
                        yield _claim(doc["id"], page_no, block.strip(), "input", item,
                                     "invoice_item_heat", heat[1].upper(), note="heat on supplier invoice item")
        if not re.search(r"\bmill test report\b", page, re.I):
            continue
        # A manufacturing country must appear in the origin part of a mill
        # certificate, not in a footer, supplier address or equipment remark.
        origin = re.search(r"^\s*origin\s*$", page, re.I | re.M)
        if not origin:
            continue
        for heat in HEAT.finditer(page):
            if any(c.isdigit() for c in heat[1]):
                yield _claim(doc["id"], page_no, heat[0].strip(), "doc", str(doc["id"]),
                             "mill_heat_id", heat[1].upper(), note="heat on mill report")
        origin_block = "\n".join(page[origin.end():].lstrip("\n").splitlines()[:5])
        for claim in MILL_COUNTRY.finditer(origin_block):
            country = normalize_country(claim[1])
            if country:
                yield _claim(doc["id"], page_no, claim[0].strip(), "doc", str(doc["id"]),
                             "mill_manufacture_country", country, "country",
                             confidence="low" if page.startswith("[Local OCR") else "medium",
                             note="country of manufacture on mill report")
