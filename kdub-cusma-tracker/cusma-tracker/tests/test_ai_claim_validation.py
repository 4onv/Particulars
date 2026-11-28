import json
from contextlib import closing

from app.config import Config
from app.db import connect
from app.extract import extract_all
from app.llm import OpenAICompatibleClient


def test_model_proposals_must_match_source_and_value(monkeypatch):
    pages = ["Ship to: Canada\nP/N: WHEEL\nInvoice number: INV-170\nPrice 5.91",
             "P/N: AXLE\nPays d’origine : Mexique\nInvoice number: INV-170\nÉmis le 15 février 2026"]
    client = OpenAICompatibleClient("https://unused.invalid", "test", "")
    def proposal(field, value, quote, **kwargs):
        return dict(predicate=field, value=value, quote=quote, **kwargs)

    candidates = [
        proposal("origin_country", "CA", "Ship to: Canada"),
        proposal("origin_country", "MX", "Manufactured in Mexico"),
        proposal("origin_country", "CA", "Pays d’origine : Mexique"),
        proposal("origin_country", "MX", "Mexique"),
        proposal("invoice_item_country", "MX", "Mexique", subject_type="input", subject_ref="WHEEL"),
        proposal("invoice_item_country", "MX", "Mexique", subject_type="input", subject_ref="AXLE"),
        proposal("invoice_no", "INV-17", "Invoice number: INV-170", page=1),
        proposal("amount", "5", "Price 5.91"),
        proposal("invoice_no", "INV-170", "Invoice number: INV-170"),
        proposal("invoice_no", "INV-170", "Invoice number: INV-170", page=2),
        proposal("doc_date", "2026-02-15", "Émis le 15 février 2026"),
        proposal("doc_date", "2026-02-16", "Émis le 15 février 2026"),
        "malformed", proposal("date", {}, "2026-09-01"),
    ]
    monkeypatch.setattr(client, "_chat", lambda text: json.dumps({"claims": candidates}))
    found = client.extract({"id": 1, "path": "source.txt"}, pages)
    assert [(c["predicate"], c["value"], c["page"]) for c in found] == [
        ("origin_country", "MX", 2), ("invoice_no", "INV-170", 2), ("doc_date", "2026-02-15", 2)]
    assert found[0]["quote"] == "Pays d’origine : Mexique"


def test_reanalysis_preserves_decisions_and_retires_legacy_unlocated_proposals(tmp_path, monkeypatch):
    cfg = Config(db_path=tmp_path / "claims.db")
    with closing(connect(cfg.db_path)) as conn:
        meta = {"pages": ["Country of origin: Canada\nInvoice INV-2\nReport R-1"]}
        conn.execute("INSERT INTO docs (id,path,sha256,kind,meta_json) VALUES (1,'doc.txt','a','txt',?)",
                     (json.dumps(meta),))
        conn.executemany("INSERT INTO claims (doc_id,subject_type,subject_ref,predicate,value,status,note,reviewed_by)"
                         " VALUES (1,'doc','1',?,?,?,?,?)", [
            ("origin_country", "Canada", "rejected", "", "reviewer"),
            ("invoice_no", "INV-2", "approved", "", "reviewer"),
            ("cert_no", "old", "proposed", "model quote not located verbatim - low confidence", None),
        ])
        client = OpenAICompatibleClient("https://unused.invalid", "test", "", conn=conn)
        monkeypatch.setattr(client, "_chat", lambda text: json.dumps({"claims": [
            {"predicate": "origin_country", "quote": "Canada", "value": "CA"},
            {"predicate": "invoice_no", "quote": "Invoice INV-2", "value": "INV-2"},
            {"predicate": "report_no", "quote": "Report R-1", "value": "R-1"},
        ]}))
        for _ in range(2):
            extract_all(conn, cfg, client, force=True)
        assert [tuple(row) for row in conn.execute("SELECT predicate,status,reviewed_by FROM claims ORDER BY id")] == [
            ("origin_country", "rejected", "reviewer"), ("invoice_no", "approved", "reviewer"),
            ("cert_no", "rejected", "source-validation"), ("report_no", "proposed", None)]
        assert conn.execute("SELECT count(*) FROM audit_log WHERE action='retire_unlocated_quote'").fetchone()[0] == 1
