"""Invoice matching and claim checks use evidence scoped to the relevant question."""
import json

from app.config import Config
from app.db import connect
from app.extract import extract_all
from app.ingest import ingest
from app.reconcile import reconcile


def test_scoped_invoice_matching_and_existing_workspace_upgrade(tmp_path):
    vault = tmp_path / "vault"
    vault.mkdir()
    (vault / "vendors.csv").write_text(
        "vendor_id,vendor_code,vendor_name,country\nA,AL,Amber Works Ltd.,CA\nB,BL,Blue Works Ltd.,US\n")
    (vault / "ap.csv").write_text(
        "invoice_no,vendor_code,amount,currency\nAB-1234,AL,10,CAD\nAB-1234,BL,30,CAD\n"
        "AB-4200,AL,10,CAD\nAB-1235,AL,12,CAD\n")
    # The invoice is issued by A. A coincidentally identical invoice number from
    # B stays outstanding. A scanned file with a matching name still needs review.
    (vault / "invoice.txt").write_text("Amber Works Ltd.\nInvoice\ninvoice_number   AB-1234\n")
    (vault / "other.txt").write_text("Amber Works Ltd.\nInvoice No: AB-1111\n")
    (vault / "shipping.txt").write_text("Amber Works Ltd.\nPacking List - Invoice AB-1235\nInvoice No: AB-1235\n")
    (vault / "AB-4200_scan.pdf").write_bytes(b"")
    cfg = Config(vault_paths=[vault], db_path=tmp_path / "db")
    c = connect(cfg.db_path)
    try:
        ingest(c, [vault])
        extract_all(c, cfg)
        doc = c.execute("SELECT * FROM docs WHERE path='invoice.txt'").fetchone()
        # Simulate an indexed record from before invoice_number was recognized.
        c.execute("DELETE FROM claims WHERE doc_id=? AND predicate='invoice_no'", (doc["id"],))
        meta = json.loads(doc["meta_json"])
        meta["supplier_tables_version"] = 1
        c.execute("UPDATE docs SET meta_json=? WHERE id=?", (json.dumps(meta), doc["id"]))
        extract_all(c, cfg)
        reconcile(c, cfg, {})
        missing = [dict(r) for r in c.execute("SELECT * FROM flags WHERE kind='MISSING_DOCUMENT'")]
        assert {(r["subject_ref"], str(r["message"]).split()[4]) for r in missing} == {
            ("BL", "AB-1234"), ("AL", "AB-1235")}
        assert "AB-4200 (AL)" in c.execute(
            "SELECT message FROM flags WHERE kind='UNREADABLE_DOCUMENT'").fetchone()[0]
        assert not c.execute("SELECT 1 FROM flags WHERE kind='NEAR_DUPLICATE'").fetchone()
        quote = c.execute("SELECT quote FROM claims WHERE doc_id=? AND predicate='invoice_no'", (doc["id"],)).fetchone()[0]
        assert quote == "invoice_number   AB-1234"
    finally:
        c.close()


def test_quality_certification_does_not_trigger_origin_marketing_check(tmp_path):
    from app.reconcile import _check_marketing

    c = connect(tmp_path / "db")
    try:
        c.execute("INSERT INTO docs(id,path,sha256) VALUES(1,'company.txt','sha')")
        sql = """INSERT INTO claims(doc_id,subject_type,subject_ref,predicate,value)
                 VALUES(1,'doc','1',?,?)"""
        c.execute(sql, ("marketing_iso_claim", "ISO 9001:2015 certified"))
        c.execute(sql, ("marketing_claim", "all inputs sourced from Canadian suppliers"))
        suppliers = {"A": {"country": "CA"}}
        inputs = {"PART": {"vendor_code": "A", "evidence": [{"type": "origin", "country": "US"}]}}
        found = []
        _check_marketing(c, suppliers, inputs, "TEST", lambda *row: found.append(row))
        assert not found
        c.execute(sql, ("marketing_claim", "100% Canadian-made"))
        _check_marketing(c, suppliers, inputs, "TEST", lambda *row: found.append(row))
        assert len(found) == 1 and "PART (US)" in found[0][4]
    finally:
        c.close()


def test_ocr_sources_stay_cited_until_reviewed(tmp_path):
    from app.evidence_assistant import assistant_context
    from app.readers import OCR_MARKER
    from app.reconcile import _attach_evidence, usable_origin_evidence

    c = connect(tmp_path / "db")
    try:
        item = {"product_line": "TEST", "vendor_code": "A", "workbook_bom": False, "bom_citation": None}
        items = {"P-1": item}
        for doc_id in (1, 2):
            page = OCR_MARKER + "\nCountry of origin: Canada"
            c.execute("INSERT INTO docs(id,path,sha256,kind,meta_json) VALUES(?,?,?,'pdf',?)",
                      (doc_id, f"invoice-{doc_id}.pdf", str(doc_id), json.dumps({"pages": [page]})))
            c.execute("INSERT INTO claims(doc_id,page,quote,subject_type,subject_ref,predicate,value)"
                      " VALUES(?,1,'Country of origin: Canada','doc',?,'origin_country','CA')",
                      (doc_id, str(doc_id)))
        args = (c, items, {1: "A", 2: "A"}, {"A": {"country": "US"}}, set(), {1: "A", 2: "A"})
        _attach_evidence(*args)
        assert not usable_origin_evidence(item["evidence"])
        record = {"component_item": "P-1", "status": "unknown", "origin_country": None}
        sources = assistant_context(record, item["evidence"])["sources"]
        assert len(sources) == 2
        assert all(s["ocrPending"] and s["quote"] and not s["usable"] for s in sources)
        c.execute("UPDATE claims SET status='approved' WHERE doc_id=1")
        _attach_evidence(*args)
        assert [e["doc_id"] for e in usable_origin_evidence(item["evidence"])] == [1]
        # An approved mill origin still requires an independently verified heat
        # link to the part when that link exists only in an OCR transcription.
        assert not usable_origin_evidence([{**usable_origin_evidence(item["evidence"])[0], "ocr_link_pending": True}])
    finally:
        c.close()
