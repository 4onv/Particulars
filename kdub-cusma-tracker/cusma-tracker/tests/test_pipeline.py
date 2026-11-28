"""End-to-end pipeline tests on the synthetic fixture vault.
These verify the trust behaviours, not just happy paths:
duplicates, conflicts, expiry, quarantine, currency gaps, bounded RVC math,
and the review-reward loop (approving evidence raises the floor)."""
from __future__ import annotations

import json
from contextlib import closing
from pathlib import Path

import pytest

from app.calc import run_calc
from app.config import Config, PROJECT_ROOT
from app.db import connect, kv_set, now
from app.export import export_dossier
from app.extract import extract_all
from app.ingest import ingest
from app.llm import make_client
from app.reconcile import reconcile

RULES = json.loads((PROJECT_ROOT / "rules.json").read_text(encoding="utf-8"))


def test_company_specific_bom_headers_and_ambiguous_mapping(tmp_path):
    from openpyxl import Workbook

    vault = tmp_path / "warehouse"
    folder = vault / "exports" / "quarter" / "003"
    folder.mkdir(parents=True)
    source = folder / "round-four.tsv"
    source.write_text("Dispatch list\nDrawing\tStock Ref\tQuantité\tCoût unitaire\tDevise\n"
                      "TROLLEY-2\tPAD-9\t2\t3,50\tCAD\n", encoding="utf-8")
    book = Workbook()
    sheet = book.active
    sheet.title = "Run 14"
    sheet.append(["Extrait atelier"])
    sheet.append(["Produit fini", "Code pièce", "Quantité", "Qté", "Unité"])
    sheet.append(["TROLLEY-2", "ROUE-4", 4, 9, "ea"])
    book.save(folder / "blue.xlsx")
    cfg = Config(vault_paths=[vault], product_line="TROLLEY-2", db_path=tmp_path / "private.db",
                 bom_columns={"parent_item": "Drawing", "component_item": "Stock Ref"})
    with closing(connect(cfg.db_path)) as conn:
        ingest(conn, cfg.vault_paths)
        extract_all(conn, cfg)
        reconcile(conn, cfg, RULES)
        records = conn.execute("SELECT component_item, qty_per, ext_std_cost, currency FROM inputs").fetchall()
        assert [tuple(row) for row in records] == [("PAD-9", 2, 7, "CAD")]
        assert conn.execute("SELECT message FROM flags WHERE kind='BOM_MAPPING'").fetchone()
        original = conn.execute("SELECT id, quote FROM claims WHERE subject_ref='PAD-9' AND predicate='qty_per'").fetchone()
        assert original["quote"] == "TROLLEY-2\tPAD-9\t2\t3,50\tCAD"
        cfg.bom_columns["qty_per"] = "Qté"
        extract_all(conn, cfg)
        reconcile(conn, cfg, RULES)
        assert not conn.execute("SELECT id FROM flags WHERE kind='BOM_MAPPING'").fetchone()
        assert conn.execute("SELECT qty_per FROM inputs WHERE component_item='ROUE-4'").fetchone()[0] == 9
        assert conn.execute("SELECT id FROM active_claims WHERE subject_ref='PAD-9' AND predicate='qty_per'").fetchone()[0] == original["id"]
        cfg.bom_columns["qty_per"] = "Quantité"
        extract_all(conn, cfg)
        reconcile(conn, cfg, RULES)
        assert conn.execute("SELECT qty_per FROM inputs WHERE component_item='ROUE-4'").fetchone()[0] == 4
        assert conn.execute("SELECT count(*) FROM active_claims WHERE subject_ref='ROUE-4' AND subject_type='bom_line' AND predicate='qty_per'").fetchone()[0] == 1


def test_workbook_revision_costs_and_source_pages(tmp_path):
    from openpyxl import Workbook
    vault = tmp_path / "vault"
    vault.mkdir()
    book = Workbook()
    summary = book.active
    summary.append(["Part no.", "Drawing / rev", "Rev date"])
    summary.append(["TEST-1", "drawing Rev C", "2025-04-01"])
    sheet = book.create_sheet("TEST-1")
    sheet.append(["Line", "Input P/N", "Description", "Qty", "UoM", "Unit cost CAD", "Ext cost CAD", "Supplier", "Origin"])
    sheet.append([1, "BOLT-1", "Bolt, plain", 2, "ea", 2.5, 5, "Test Supplies", "Canada"])
    prices = book.create_sheet("Prices")
    prices.append(["Part no.", "Price CAD", "Material CAD", "Unit cost CAD"])
    prices.append(["TEST-1", 20, 5, 10])
    prices.append(["OTHER-1", 50, 20, 32])
    book.save(vault / "evidence.xlsx")
    cfg = Config(vault_paths=[vault], product_line="TEST-1", db_path=tmp_path / "test.db")
    conn = connect(cfg.db_path)
    try:
        ingest(conn, cfg.vault_paths)
        extract_all(conn, cfg)
        reconcile(conn, cfg, {})
        shot = run_calc(conn, cfg, {})
        item, = shot["inputs"]
        assert (item["value_cad"], item["description"], item["status"]) == (5, "Bolt, plain", "unknown")
        assert shot["rvc"]["transaction_value"]["tv"] == 20
        assert shot["rvc"]["net_cost"]["nc"] is None
        citation, = [e for e in json.loads(conn.execute("SELECT evidence_json FROM inputs").fetchone()[0])
                     if e["type"] == "draft"]
        source = conn.execute("SELECT meta_json FROM docs WHERE id=?", (citation["doc_id"],)).fetchone()
        assert citation["page"] == 2 and citation["quote"] in json.loads(source[0])["pages"][1]
    finally:
        conn.close()


def test_remote_extraction_cache_respects_source_and_provider(tmp_path, monkeypatch):
    cfg = {"provider": "openai-compat", "base_url": "https://first.invalid", "model": "test"}
    doc = {"id": 1, "path": "invoice.txt"}
    pages = ["Country of origin: Canada"]
    calls = []

    def fake_chat(self, prompt):
        calls.append(prompt)
        return json.dumps({"claims": [{"predicate": "origin_country", "value": "CA",
                                       "quote": "Canada", "confidence": "high"}]})

    with closing(connect(tmp_path / "cache.db")) as conn:
        client = make_client(cfg, conn=conn)
        monkeypatch.setattr(type(client), "_chat", fake_chat)
        assert client.extract(doc, pages)[0]["confidence"] == "high"
        conn.commit()
    with closing(connect(tmp_path / "cache.db")) as conn:
        client = make_client(cfg, conn=conn)
        assert client.extract(doc, pages)[0]["page"] == 1
        assert len(calls) == 1
        assert client.extract(doc, ["Changed invoice"])[0]["confidence"] == "low"
        make_client(dict(cfg, base_url="https://second.invalid"), conn=conn).extract(doc, pages)
        assert len(calls) == 3
        monkeypatch.setattr(type(client), "_chat", lambda self, prompt: "{}")
        with pytest.raises(ValueError, match="claims list"):
            client.extract(doc, ["Invalid provider response"])
        assert conn.execute("SELECT COUNT(*) FROM llm_cache").fetchone()[0] == 3


def _kinds(conn):
    return {r["kind"] for r in conn.execute("SELECT DISTINCT kind FROM flags")}


def test_ingest_finds_byte_duplicate(env):
    conn, _ = env
    dups = conn.execute("SELECT * FROM docs WHERE duplicate_of IS NOT NULL").fetchall()
    assert len(dups) == 1
    canon = conn.execute("SELECT * FROM docs WHERE id = ?", (dups[0]["duplicate_of"],)).fetchone()
    assert canon["sha256"] == dups[0]["sha256"]
    assert "DUPLICATE_FILE" in _kinds(conn)


def test_all_planted_issues_found(env):
    conn, _ = env
    kinds = _kinds(conn)
    expected = {
        "DUPLICATE_FILE", "NEAR_DUPLICATE", "EXPIRED_CERT", "CONFLICT_ORIGIN",
        "UNKNOWN_ORIGIN", "MISSING_DOCUMENT", "CURRENCY_GAP", "DRAFT_CONFLICT",
        "REVISION_CONFLICT", "PUBLIC_CLAIM_CONFLICT", "STALE_EVIDENCE",
        "NO_TRADE_CONTENT", "SENSITIVE_FILE",
    }
    missing = expected - kinds
    assert not missing, f"planted issues missed: {missing}"


def test_missing_document_count(env):
    conn, _ = env
    n = conn.execute("SELECT COUNT(*) AS n FROM flags WHERE kind='MISSING_DOCUMENT'").fetchone()["n"]
    assert n >= 3  # KP-26-0214, WC-26-0077, Attachment A-1
    msgs = " ".join(r["message"] for r in conn.execute(
        "SELECT message FROM flags WHERE kind='MISSING_DOCUMENT'"))
    assert "KP-26-0214" in msgs and "WC-26-0077" in msgs and "A-1" in msgs


def test_steel_origin_conflict(env):
    conn, _ = env
    row = conn.execute("SELECT * FROM inputs WHERE component_item='RM-STL-HR-476'").fetchone()
    assert row["status"] == "conflict"
    ev = json.loads(row["evidence_json"])
    countries = {e["country"] for e in ev if e.get("type") in ("origin", "mill") and e.get("country")}
    assert countries == {"CA", "US"}


def test_pads_unknown_origin(env):
    conn, _ = env
    row = conn.execute("SELECT * FROM inputs WHERE component_item='PC-ISOPAD-40A'").fetchone()
    assert row["status"] == "unknown"
    fl = conn.execute("SELECT * FROM flags WHERE kind='UNKNOWN_ORIGIN' AND severity='high'"
                      " AND subject_ref='PC-ISOPAD-40A'").fetchone()
    assert fl is not None
    draft = conn.execute("SELECT * FROM flags WHERE kind='DRAFT_UNVERIFIED'"
                         " AND subject_ref='PC-ISOPAD-40A'").fetchone()
    assert draft is not None


def test_draft_conflict_on_fasteners(env):
    conn, _ = env
    fl = conn.execute("SELECT * FROM flags WHERE kind='DRAFT_CONFLICT'"
                      " AND subject_ref='HW-FST-KIT-M10'").fetchone()
    assert fl is not None
    assert "US" in fl["message"] or "CA" in fl["message"]


def test_sensitive_file_quarantined(env):
    conn, _ = env
    hr = conn.execute("SELECT * FROM docs WHERE path LIKE '%hr_contacts%'").fetchone()
    assert hr is not None
    meta = json.loads(hr["meta_json"])
    assert meta.get("sensitive") is True
    assert "pages" not in meta  # content was never read
    n = conn.execute("SELECT COUNT(*) AS n FROM claims WHERE doc_id = ?", (hr["id"],)).fetchone()["n"]
    assert n == 0
    assert conn.execute("SELECT COUNT(*) AS n FROM flags WHERE kind='SENSITIVE_FILE'").fetchone()["n"] == 1


def test_noise_has_no_claims(env):
    conn, _ = env
    hock = conn.execute("SELECT * FROM docs WHERE path LIKE '%hockey%'").fetchone()
    n = conn.execute("SELECT COUNT(*) AS n FROM claims WHERE doc_id = ?", (hock["id"],)).fetchone()["n"]
    assert n == 0
    assert conn.execute("SELECT COUNT(*) AS n FROM flags WHERE kind='NO_TRADE_CONTENT'"
                        " AND subject_ref = ?", (hock["path"],)).fetchone()["n"] == 1


def test_expired_cert_flagged(env):
    conn, _ = env
    fl = conn.execute("SELECT * FROM flags WHERE kind='EXPIRED_CERT'").fetchone()
    assert fl is not None
    assert "2025-08-09" in fl["message"]


def test_bounded_rvc_math_without_fx(env):
    conn, cfg = env
    snap = run_calc(conn, cfg, RULES)
    assert snap["fx"]["resolved"] is False
    assert any("FX" in u for u in snap["unresolved"])
    assert snap["rvc"]["transaction_value"]["floor"] == pytest.approx(87.51, abs=0.02)
    assert snap["rvc"]["transaction_value"]["mid"] == pytest.approx(92.25, abs=0.02)
    assert snap["rvc"]["transaction_value"]["ceiling"] == pytest.approx(100.0, abs=0.01)
    assert snap["rvc"]["net_cost"]["floor"] == pytest.approx(85.46, abs=0.03)
    assert snap["canadian_content"]["floor"] == pytest.approx(26.94, abs=0.02)
    assert snap["canadian_content"]["ceiling"] == pytest.approx(90.12, abs=0.02)


def test_fx_recorded_changes_basis_and_keeps_numbers(env):
    conn, cfg = env
    kv_set(conn, "fx_usd_cad", "1.0")
    snap = run_calc(conn, cfg, RULES)
    assert snap["fx"]["resolved"] is True
    assert snap["fx"]["usd_cad"] == 1.0
    assert snap["rvc"]["transaction_value"]["floor"] == pytest.approx(87.51, abs=0.02)
    assert snap["materials_total_cad"] == pytest.approx(68.30, abs=0.01)


def test_sensitivity_ranks_steel_first(env):
    conn, cfg = env
    kv_set(conn, "fx_usd_cad", "1.0")
    snap = run_calc(conn, cfg, RULES)
    top = snap["sensitivity"][0]
    assert top["component"] == "RM-STL-HR-476"
    assert top["ca_gain"] == pytest.approx(47.0, abs=0.05)


def test_approval_of_evidence_raises_floor(env):
    conn, cfg = env
    row = conn.execute(
        "SELECT c.* FROM claims c JOIN docs d ON d.id = c.doc_id"
        " WHERE c.predicate='origin_country' AND c.value='US'"
        "   AND d.path LIKE '%Boltamer%'").fetchone()
    assert row is not None
    conn.execute("UPDATE claims SET status='approved', reviewed_at=?, reviewed_by='test'"
                 " WHERE id=?", (now(), row["id"]))
    conn.commit()
    reconcile(conn, cfg, RULES)
    snap = run_calc(conn, cfg, RULES)
    assert snap["rvc"]["transaction_value"]["floor"] == pytest.approx(92.25, abs=0.02)
    assert snap["rvc"]["transaction_value"]["floor"] == pytest.approx(
        snap["rvc"]["transaction_value"]["mid"], abs=0.02)


def test_french_docs_extracted_with_language(env):
    conn, _ = env
    fr = conn.execute("SELECT * FROM docs WHERE path LIKE '%facture_MV%'").fetchone()
    # bilingual header ("FACTURE / INVOICE") -> doc may classify mixed; the
    # claim-level language is what matters for bilingual handling
    assert fr["language"] in ("fr", "mixed")
    claims = conn.execute(
        "SELECT * FROM claims WHERE doc_id = ? AND predicate='origin_country'", (fr["id"],)).fetchall()
    assert claims and claims[0]["value"] == "CA"
    assert claims[0]["language"] == "fr"


def test_export_dossier(env, tmp_path):
    conn, _ = env
    files = export_dossier(conn, RULES, out_dir=tmp_path / "exports")
    data = json.loads(Path(files["json"]).read_text(encoding="utf-8"))
    assert "disclaimer" in data
    assert len(data["inputs"]) == 6
    assert data["review_state"]["proposed"] > 0
    assert any(i["origin_status"] == "conflict" for i in data["inputs"])
    assert Path(files["csv"]).exists()


def test_mock_vault_if_present(env, tmp_path):
    """If the shipped mock_vault_FAKE_DATA exists next to the project, run the
    same pipeline against it - it must surface every planted issue too."""
    vault = PROJECT_ROOT.parent / "mock_vault_FAKE_DATA"
    if not vault.exists():
        pytest.skip("mock_vault_FAKE_DATA not present")
    cfg = Config(vault_paths=[vault], db_path=tmp_path / "mock.db")
    conn = connect(cfg.db_path)
    try:
        ingest(conn, cfg.vault_paths)
        extract_all(conn, cfg)
        reconcile(conn, cfg, RULES)
        kinds = {r["kind"] for r in conn.execute("SELECT DISTINCT kind FROM flags")}
        assert {"CONFLICT_ORIGIN", "EXPIRED_CERT", "CURRENCY_GAP",
                "MISSING_DOCUMENT", "SENSITIVE_FILE"} <= kinds
    finally:
        conn.close()
