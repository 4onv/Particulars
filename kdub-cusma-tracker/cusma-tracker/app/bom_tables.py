"""Map source table headers to BOM claims; keep the original row as the citation."""
import csv
import re
from collections import defaultdict
from decimal import Decimal

from .countries import strip_accents
from .llm import MockLLM, _claim


ALIASES = {
    "parent_item": ("assembly", "assembly id", "assembly number", "parent part", "parent sku", "finished product", "finished good", "product sku", "produit fini", "référence produit", "code assemblage", "article parent", "assemblage"),
    "component_item": ("component", "component id", "component sku", "component code", "child part", "part number", "material code", "component part number", "part no", "sku", "composant", "référence composant", "code pièce", "numéro de pièce", "article enfant"),
    "qty_per": ("qty", "quantity", "quantity per", "quantity per assembly", "qty per assembly", "usage quantity", "quantité", "qté", "quantité par assemblage"),
    "component_desc": ("description", "part description", "component description", "désignation", "description composant", "libellé"),
    "std_cost": ("unit cost", "standard cost", "cost per unit", "coût unitaire", "coût standard", "prix unitaire"),
    "ext_std_cost": ("extended cost", "line cost", "coût étendu", "coût total", "coût de ligne"),
    "cost_currency": ("currency", "currency code", "devise", "monnaie"),
    "vendor_code": ("supplier id", "vendor id", "supplier code", "code fournisseur", "identifiant fournisseur"),
    "supplier_name": ("supplier", "vendor name", "supplier name", "fournisseur", "nom fournisseur"),
    "uom": ("unit", "unit of measure", "unité", "unité de mesure"),
    "parent_rev": ("revision", "revision code", "révision", "indice de révision"),
    "eff_date": ("effective date", "valid from", "date d’effet", "date de prise d’effet"),
    "bom_origin_statement": ("origin", "country of origin", "pays d’origine", "origine"),
    "hs_suggestion": ("suggested hs code", "hs code", "code sh"),
    "material_source": ("make buy", "make or buy", "fabriqué ou acheté"),
}
REQUIRED = ("parent_item", "component_item", "qty_per")
NUMERIC = ("qty_per", "std_cost", "ext_std_cost")
CANONICAL_CSV_FIELDS = {name: name for name in (
    "parent_item", "component_item", "parent_rev", "component_desc", "qty_per", "uom",
    "std_cost", "ext_std_cost", "vendor_code", "eff_date")}
CANONICAL_CSV_FIELDS["make_buy"] = "material_source"


def _normal(text):
    return " ".join(re.findall(r"[a-z0-9]+", strip_accents(text).lower()))


DEFAULT_FIELDS = {_normal(label): field for field, labels in ALIASES.items() for label in (*labels, field)}


def validate_columns(columns):
    if not isinstance(columns, dict):
        raise ValueError("bom_columns must map BOM field names to source column headings.")
    headings = set()
    for field, label in columns.items():
        if field not in ALIASES or not isinstance(label, str) or not _normal(label):
            raise ValueError(f"Invalid bom_columns entry for {field!r}.")
        if _normal(label) in headings:
            raise ValueError("Each heading in bom_columns must identify only one field.")
        headings.add(_normal(label))


def _columns(cells, configured):
    normalized = [_normal(cell) for cell in cells]
    # A configured heading overrides synonyms only on sheets that actually have it.
    explicit = {field: label for field, label in configured.items() if label in normalized}
    selected = {label: field for field, label in explicit.items()}
    columns = []
    for i, (original, key) in enumerate(zip(cells, normalized)):
        field = selected.get(key)
        if not field:
            inferred = DEFAULT_FIELDS.get(key)
            field = inferred if inferred not in explicit else None
        columns.append({"header": original, "field": field, "index": i})
    return columns


def _number(value):
    value = value.replace("\u202f", " ").replace("\xa0", " ").strip()
    if re.fullmatch(r"\d{1,3}(?: \d{3})+(?:[.,]\d+)?", value):
        value = value.replace(" ", "")
    if re.fullmatch(r"(?:\d+)(?:\.\d+)?", value):
        return value
    if re.fullmatch(r"\d+,\d{1,2}|0,\d+", value):
        return str(Decimal(value.replace(",", ".")))
    return None


def _candidate(lines, kind, configured):
    delimiters = (",",) if kind == "xlsx" else (",", ";", "\t", "|")
    for i, line in enumerate(lines):
        for delimiter in delimiters:
            if delimiter not in line or line.lstrip().startswith("#"):
                continue
            cells = next(csv.reader([line], delimiter=delimiter))
            columns = _columns(cells, configured)
            fields = {c["field"] for c in columns if c["field"]}
            # A generic SKU + quantity is just as likely to be an invoice or a
            # stock count. Without a parent, only flag explicit component tables.
            component_header = {_normal(c["header"]) for c in columns if c["field"] == "component_item"}
            explicit_component = component_header & {
                "component", "component id", "component sku", "component code", "component item",
                "child part", "component part number", "composant", "reference composant", "article enfant",
                configured.get("component_item")}
            if ("parent_item" in fields and fields & {"component_item", "qty_per"} or
                    explicit_component and "qty_per" in fields):
                yield i, delimiter, columns
                break


def _table(doc, page, sheet, start, delimiter, columns, lines):
    issues, issues_fr = [], []

    def problem(en, fr):
        issues.append(en)
        issues_fr.append(fr)

    indices = defaultdict(list)
    for column in columns:
        if column["field"]:
            indices[column["field"]].append(column["index"])
    missing = [f for f in REQUIRED if f not in indices]
    duplicates = [f for f, positions in indices.items() if len(positions) > 1]
    if missing:
        fields = ", ".join(missing)
        problem(f"Map the missing fields: {fields}.", f"Associez les champs manquants : {fields}.")
    if duplicates:
        fields = ", ".join(duplicates)
        problem(f"Multiple headers match these fields: {fields}. Select one heading per field.",
                f"Plusieurs colonnes correspondent à ces champs : {fields}. Choisissez une colonne par champ.")
    claims, seen = [], set()
    if not issues:
        reader = csv.reader(lines, delimiter=delimiter, strict=True)
        last = 0
        try:
            for values in reader:
                quote = "".join(lines[last:reader.line_num]).rstrip("\r\n")
                source_row = start + last + 2
                last = reader.line_num
                if not any(v.strip() for v in values) or quote.lstrip().startswith("#"):
                    continue
                data = {field: values[pos[0]].strip() if pos[0] < len(values) else "" for field, pos in indices.items()}
                if not data["parent_item"] and not data["component_item"] and not data["qty_per"]:
                    continue
                if any(not data[k] for k in REQUIRED):
                    problem(f"Row {source_row} is missing a required value.", f"Il manque une valeur obligatoire à la ligne {source_row}.")
                    break
                invalid = next((f for f in NUMERIC if data.get(f) and _number(data[f]) is None), None)
                if invalid:
                    problem(f"Row {source_row} needs an unambiguous nonnegative number for {invalid}.",
                            f"À la ligne {source_row}, indiquez un nombre positif ou nul sans ambiguïté pour {invalid}.")
                    break
                revision = data.pop("parent_rev", "")
                component = data.pop("component_item")
                key = (data["parent_item"], revision, component)
                if key in seen:
                    problem(f"Row {source_row} repeats a component in the same assembly and revision.",
                            f"La ligne {source_row} répète un composant dans le même assemblage et la même révision.")
                    break
                seen.add(key)
                for field, value in data.items():
                    if value:
                        claims.append(_claim(doc["id"], page, quote, "bom_line", component, field,
                                             _number(value) if field in NUMERIC else value,
                                             "number" if field in NUMERIC else "date" if field == "eff_date" else "text",
                                             language=doc["language"] or "und", confidence="high",
                                             note=f"mapped BOM rev={revision}"))
        except csv.Error:
            problem("The table contains an invalid quoted row.", "Le tableau contient une ligne dont les guillemets sont incorrects.")
        if not seen and not issues:
            problem("No material rows follow the header.", "Aucune ligne de matière ne suit l’en-tête.")
    return {"page": page, "sheet": sheet, "header_row": start+1, "columns": columns,
            "issues": issues, "issues_fr": issues_fr, "legacy": False,
            "row_count": 0 if issues else len(seen), "claims": [] if issues else claims}


def _legacy_table(page, sheet, start, fields, count, derived=None):
    return {"page": page, "sheet": sheet, "header_row": start + 1, "columns": fields,
            "issues": [] if count else ["No material rows follow the header."],
            "issues_fr": [] if count else ["Aucune ligne de matière ne suit l’en-tête."],
            "legacy": bool(count), "row_count": count, "claims": [], "derived": derived or {}}


def _canonical_csv(doc, start, delimiter, fields, headers):
    if doc["kind"] != "csv" or start != 0 or delimiter != "," or len(headers) != 1:
        return False
    assigned = [c["field"] for c in fields if c["field"]]
    return (set(REQUIRED) <= set(assigned) and len(assigned) == len(set(assigned)) and
            all(c["field"] == CANONICAL_CSV_FIELDS.get(c["header"].strip().lower()) for c in fields))


def inspect_bom_tables(doc, pages, columns):
    if doc["kind"] not in ("csv", "xlsx"):
        return []
    validate_columns(columns)
    configured = {field: _normal(label) for field, label in columns.items()}
    result = []
    workbook_rows = defaultdict(int)
    if doc["kind"] == "xlsx" and any(re.search(r"\binput[\s_/]+p[\s_/]+n\b", p, re.I) for p in pages):
        for claim in MockLLM()._workbook(doc["id"], pages):
            if claim["subject_type"] == "bom_line" and claim["predicate"] == "parent_item":
                workbook_rows[claim["page"]] += 1
    for page, source in enumerate(pages, 1):
        sheet = ""
        if doc["kind"] == "xlsx" and source.startswith("### Sheet: "):
            title, _, source = source.partition("\n")
            sheet = title.removeprefix("### Sheet: ")
        lines = source.splitlines(keepends=True)
        headers = list(_candidate(lines, doc["kind"], configured))
        if page in workbook_rows and not any("parent_item" == c["field"] for _, _, fields in headers for c in fields):
            sheet_fields = {"input p n": "component_item", "unit cost cad": "std_cost",
                            "ext cost cad": "ext_std_cost", "hs suggested": "hs_suggestion"}
            for start, line in enumerate(lines):
                cells = next(csv.reader([line]))
                names = {_normal(c) for c in cells}
                if {"input p n", "line", "qty", "unit cost cad", "ext cost cad"} <= names:
                    fields = _columns(cells, {})
                    for c in fields:
                        c["field"] = sheet_fields.get(_normal(c["header"]), c["field"])
                    result.append(_legacy_table(page, sheet, start, fields, workbook_rows[page],
                                                {"parent_item": "sheet-title", "cost_currency": "CAD"}))
                    break
            continue
        for idx, (start, delimiter, fields) in enumerate(headers):
            end = headers[idx+1][0] if idx+1 < len(headers) else len(lines)
            if _canonical_csv(doc, start, delimiter, fields, headers):
                legacy = MockLLM()._structured_csv(doc, source, {})
                count = sum(c["predicate"] == "parent_item" for c in legacy)
                result.append(_legacy_table(page, sheet, start, fields, count))
            else:
                result.append(_table(doc, page, sheet, start, delimiter, fields, lines[start+1:end]))
    return result
