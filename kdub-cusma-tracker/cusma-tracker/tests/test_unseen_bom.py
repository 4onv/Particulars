"""Synthetic exports from companies with different BOM layouts."""
from contextlib import closing
from io import BytesIO
import json
from zipfile import ZipFile

from openpyxl import Workbook

from app.browser_analysis import analyze_archive
from app.config import Config
from app.db import connect
from app.extract import _store_claim, extract_all
from app.ingest import ingest
from app.llm import MockLLM
from app.reconcile import reconcile


def test_mixed_company_exports_keep_real_parts_and_surface_bad_table(tmp_path):
    book = Workbook()
    book.active.title = "Assemblage de pompes"
    book.active.append(["Extrait des opérations"])
    book.active.append(["Numéro d’assemblage\nAssembly No.", "Réf composant / Component P/N",
                        "Qté par assemblage\nQty per assembly", "Coût unitaire / Unit cost",
                        "Devise / Currency", "Pays d’origine / Country of origin"])
    book.active.append(["PUMP-Q", "ROTOR-A", 2, "1.234,50", "CAD", "Canada"])
    buffer = BytesIO()
    book.save(buffer)
    archive = tmp_path / "foreign-layouts.zip"
    with ZipFile(archive, "w") as vault:
        vault.writestr("atelier/extrait.xlsx", buffer.getvalue())
        vault.writestr("delivery/manufacturing.tsv", "Parent SKU\tChild part\tQty\tUnit cost\tCurrency\n"
                      "PUMP-Q\tMOUNT-K\t1\t1,234.60\tCAD\n")
        vault.writestr("stock/aisle.csv", "SKU,Quantity,Location\nUNRELATED,17,North\n")
        vault.writestr("delivery/shifting.csv", "parent_item,component_item,qty_per,std_cost\n"
                      "PUMP-Q,EXTRA,1,234,56\n")
    result = analyze_archive(archive)
    assert result["type"] == "done"
    pack = result["pack"]
    dossier = json.loads(pack["files"]["downloads/particulars-dossier.json"])
    assert {(i["component"], i["qty_per"], i["ext_std_cost"]) for i in dossier["inputs"]} == {
        ("ROTOR-A", 2, 2469), ("MOUNT-K", 1, 1234.60)}
    rotor = next(i for i in dossier["inputs"] if i["component"] == "ROTOR-A")
    assert rotor["origin_status"] == "unknown"
    draft, = [e for e in rotor["evidence"] if e["type"] == "draft"]
    assert draft["page"] == 1 and "1.234,50" in draft["quote"]
    assert any(f["kind"] == "BOM_MAPPING" and "Row 2 has more values" in f["message"] for f in dossier["flags"])


def test_ambiguous_quantity_and_duplicate_component_return_specific_feedback(tmp_path):
    archive = tmp_path / "two-tables.zip"
    with ZipFile(archive, "w") as vault:
        vault.writestr("batch/table.tsv", "Assembly\tComponent\tQuantité / Qty\n"
                      "FAB-A\tTANK-D\t1,234\n")
        vault.writestr("batch/line.csv", "parent_item,component_item,qty_per\n"
                      "FAB-A,TANK-D,1\nFAB-A,TANK-D,2\n")
    result = analyze_archive(archive)
    assert result["code"] == "mapping_required"
    issues = {i["file"]: i for i in result["issues"]}
    assert "Row 2 needs an unambiguous" in issues["table.tsv"]["en"]
    assert "ligne 2" in issues["table.tsv"]["fr"]
    assert "Row 3 repeats a component" in issues["line.csv"]["en"]
    assert "ligne 3" in issues["line.csv"]["fr"]


def test_recheck_old_canonical_table_preserves_review_history(tmp_path):
    vault = tmp_path / "vault"
    vault.mkdir()
    text = "parent_item,component_item,qty_per\nY-7,R-2,1\nY-7,R-2,2\n"
    (vault / "plant.csv").write_text(text, encoding="utf-8")
    (vault / "validated.csv").write_text("parent_item,component_item,qty_per\nY-7,R-3,2\n", encoding="utf-8")
    cfg = Config(db_path=tmp_path / "db", vault_paths=[vault], product_line="Y-7")
    with closing(connect(cfg.db_path)) as conn:
        ingest(conn, cfg.vault_paths)
        for row in conn.execute("SELECT * FROM docs").fetchall():
            doc = dict(row)
            meta = json.loads(doc["meta_json"])
            for claim in MockLLM()._structured_csv(doc, meta["pages"][0], {}):
                _store_claim(conn, claim)
            meta["bom_profile"] = {"version": 1, "columns": {}}
            conn.execute("UPDATE docs SET meta_json=? WHERE id=?", (json.dumps(meta), doc["id"]))
        approvals = dict(conn.execute("SELECT subject_ref,MIN(id) FROM claims WHERE predicate='qty_per' GROUP BY subject_ref"))
        for claim_id in approvals.values():
            conn.execute("UPDATE claims SET status='approved' WHERE id=?", (claim_id,))
        extract_all(conn, cfg)
        reconcile(conn, cfg, {})
        for component, expected in (("R-2", "superseded_bom_line"), ("R-3", "bom_line")):
            row = conn.execute("SELECT subject_type,status FROM claims WHERE id=?", (approvals[component],)).fetchone()
            assert tuple(row) == (expected, "approved")
        assert [row[0] for row in conn.execute("SELECT component_item FROM inputs")] == ["R-3"]
        assert conn.execute("SELECT 1 FROM flags WHERE kind='BOM_MAPPING'").fetchone()
