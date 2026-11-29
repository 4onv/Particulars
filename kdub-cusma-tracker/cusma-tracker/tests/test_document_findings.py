from contextlib import closing
import json

from fastapi.testclient import TestClient
from lxml import html

from app.db import connect
from app.server import create_app


def test_vault_indexes_linked_part_without_exposing_quarantined_references(env):
    conn, cfg = env
    withheld = conn.execute("SELECT id FROM docs WHERE json_extract(meta_json,'$.sensitive')=1").fetchone()[0]
    conn.execute("INSERT INTO claims(doc_id,subject_type,subject_ref,predicate,value) VALUES(?,?,?,?,?)",
                 (withheld, "doc", str(withheld), "invoice_no", "WITHHELD-TEST-REF"))
    conn.commit()
    with TestClient(create_app(cfg)) as client:
        response = client.get("/docs")
        assert response.status_code == 200
        assert "WITHHELD-TEST-REF" not in response.text
        page = html.fromstring(response.text)
        invoice, = page.xpath("//details[.//strong[text()='inv_NL-26-1107.txt']]")
        assert "RM-STL-HR-476" in json.loads(invoice.get("data-document-refs"))


def test_document_links_both_origin_sources_and_duplicate_pair(env):
    conn, cfg = env
    conflict = conn.execute("SELECT id FROM flags WHERE kind='CONFLICT_ORIGIN'").fetchone()[0]
    duplicate = conn.execute("SELECT id FROM flags WHERE kind='DUPLICATE_FILE'").fetchone()[0]
    docs = {r["path"].replace("\\", "/").split("/")[-1]: r["id"] for r in conn.execute("SELECT id,path FROM docs")}
    pair = [docs["inv_NL-26-1107.txt"], docs["mtr_heat_552301.txt"]]
    with TestClient(create_app(cfg), follow_redirects=False) as client:
        def related(did, fid):
            page = html.fromstring(client.get(f"/doc/{did}").text)
            return page.xpath("//*[@data-document-flags]//a[@data-document-flag=$fid]", fid=str(fid))

        for did in pair:
            link, = related(did, conflict)
            assert link.get("href") == f"/flags?status=all#flag-{conflict}"
            assert link.xpath(".//*[@data-flag-status]/text()") == ["Open"]
        assert not related(docs["inv_NL-25-0416.txt"], conflict)  # same supplier, older evidence
        assert related(docs["inv_NL-26-1107 (copy).txt"], duplicate)
        assert related(pair[0], duplicate)

        assert client.post(f"/flag/{conflict}/confirm").status_code == 303
        assert client.post("/pipeline/rebuild").status_code == 303
        assert related(pair[1], conflict)[0].xpath(".//*[@data-flag-status]/text()") == ["Confirmed"]
        board = html.fromstring(client.get("/flags?status=all").text)
        assert board.xpath(f"//details[@id='flag-{conflict}']//a[starts-with(@href,'/doc/{pair[1]}')]")


def test_earlier_database_recovers_document_links_without_reopening_decisions(env):
    conn, cfg = env
    fid = conn.execute("SELECT id FROM flags WHERE kind='CONFLICT_ORIGIN'").fetchone()[0]
    docs = {r[0] for r in conn.execute("SELECT doc_id FROM flag_documents WHERE flag_id=?", (fid,))}
    assert len(docs) > 1
    conn.execute("UPDATE flags SET status='dismissed' WHERE id=?", (fid,))
    conn.execute("DROP TABLE flag_documents")
    conn.execute("PRAGMA user_version=1")
    conn.commit()
    with closing(connect(cfg.db_path)) as upgraded:
        assert docs == {r[0] for r in upgraded.execute("SELECT doc_id FROM flag_documents WHERE flag_id=?", (fid,))}
        assert upgraded.execute("SELECT status FROM flags WHERE id=?", (fid,)).fetchone()[0] == "dismissed"
