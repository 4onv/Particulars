import json
from zipfile import ZipFile

from app.browser_analysis import analyze_archive


def test_browser_import_can_resume_after_mapping_and_assembly_choice(tmp_path):
    archive = tmp_path / "Assemblies.zip"
    with ZipFile(archive, "w") as vault:
        vault.writestr("records/dispatch.tsv", "Batch\tStock\tPcs\nQ-3\tPT-1\t3\nQ-7\tPT-2\t1\n")
        vault.writestr("records/config.json", json.dumps({"workspace_name": "Rivets",
                       "db_path": "/ignored", "vault_paths": ["/ignored"], "llm": {"provider": "openai"}}))
    missing = analyze_archive(archive)
    assert missing["code"] == "mapping_required" and set(missing["headers"]) >= {"Batch", "Stock", "Pcs"}
    mapping = {"parent_item": "Batch", "component_item": "Stock", "qty_per": "Pcs"}
    assert analyze_archive(archive, {"bom_columns": mapping}) == {"type": "products", "products": ["Q-3", "Q-7"]}
    result = analyze_archive(archive, {"bom_columns": mapping, "product": "Q-7"})
    assert result["type"] == "done"
    pack = result["pack"]
    assert pack["workspace"] == "Rivets" and pack["materials"] == 1
    assert "input/PT-2/index.html" in pack["files"] and "input/PT-1/index.html" not in pack["files"]
    assert json.loads(pack["files"]["downloads/particulars-dossier.json"])["product_line"] == "Q-7"


def test_revision_numbers_and_effective_dates_in_a_new_company_zip(tmp_path):
    archive = tmp_path / "Pump house.zip"
    with ZipFile(archive, "w") as vault:
        vault.writestr("production/week-12.tsv",
                       "Assembly\tRevision\tEffective date\tPart number\tQuantity\n"
                       "PUMP\tR2.9\t2026-03-01\tSEAL\t1\n"
                       "PUMP\tR2.10\t2026-03-01\tSEAL\t3\n"
                       "PUMP\tR3\t2025-03-01\tSEAL\t8\n")
    result = analyze_archive(archive)
    assert result["type"] == "done"
    dossier = json.loads(result["pack"]["files"]["downloads/particulars-dossier.json"])
    seal, = dossier["inputs"]
    assert (seal["component"], seal["revision"], seal["qty_per"]) == ("SEAL", "R2.10", 3)
