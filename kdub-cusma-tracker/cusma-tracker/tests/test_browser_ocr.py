import json
from contextlib import closing

from app import browser_ocr
from app.db import connect, kv_get
from app.ingest import ingest


def test_scan_review_preserves_pages_and_excludes_private_files(tmp_path, monkeypatch):
    vault = tmp_path / "vault"
    vault.mkdir()
    for name in ("mixed.pdf", "scan.tif", "DO_NOT_SHARE.png"):
        (vault / name).write_bytes(name.encode())
    # A mixed PDF has selectable text on page one and only a scan on page two.
    monkeypatch.setattr("app.readers.read_document", lambda path, kind:
                        (["Selectable original", ""] if kind == "pdf" else [""], "en"))
    db = tmp_path / "local.db"
    with closing(connect(db)) as conn:
        ingest(conn, [vault])
        doc_id = conn.execute("SELECT id FROM docs WHERE kind='pdf'").fetchone()[0]
        private_id = conn.execute("SELECT id FROM docs WHERE kind='img' AND language='withheld'").fetchone()[0]
        assert browser_ocr.plan(conn) == {"type": "ocr", "tasks": [{"id": doc_id, "page": 2}], "total": 2}
    assert browser_ocr.image_bytes(db, private_id, 1) == b""
    assert browser_ocr.image_bytes(db, doc_id, 1) == b""
    result = browser_ocr.save(db, [
        {"id": doc_id, "page": 1, "state": "read", "text": "Must not replace original"},
        {"id": doc_id, "page": 2, "state": "read", "text": "Country of origin: Canada"},
        {"id": private_id, "page": 1, "state": "read", "text": "Must not enter the index"},
    ])
    assert result == {"total": 2, "read": 1, "blank": 0, "failed": 0, "timed_out": 0, "skipped": 1}
    with closing(connect(db)) as conn:
        meta = json.loads(conn.execute("SELECT meta_json FROM docs WHERE id=?", (doc_id,)).fetchone()[0])
        assert meta["pages"] == ["Selectable original", "[Local OCR transcription]\nCountry of origin: Canada"]
        assert meta["browser_ocr_pages"] == [2]
        assert json.loads(kv_get(conn, "browser_ocr_report")) == result
