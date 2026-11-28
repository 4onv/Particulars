"""Unfamiliar supplier documents, including plausible claims a reviewer must decline."""
import json
from contextlib import closing

from app.config import Config
from app.db import connect
from app.extract import extract_all
from app.ingest import ingest
from app.reconcile import reconcile


def test_new_supplier_documents_keep_only_explicit_item_origins(tmp_path):
    vault = tmp_path / "records"
    vault.mkdir()
    documents = {
        "bill.tsv": "Assembly\tComponent\tQuantity\tSupplier\n"
                    "WK-8\tXC75\t2\tMerle\nWK-8\tB93\t1\tMerle\nWK-8\tP3\t1\tMerle\n",
        "names.csv": "vendor_code,vendor_name,country\nMER,Atelier Merle Inc.,CA\n",
        "supplier.txt": "Atelier Merle Inc.\nFACTURE\nPays de livraison : Canada\n"
                        "Pays d’origine | Quantité | Code article | Désignation\n"
                        "Japon | 2 | XC75 | Rondelle\nBrésil | 1 | B93 | Patin\n"
                        "Canada? | 1 | P3 | Support\n",
        "requests.txt": "Atelier Merle Inc.\nP3\nShip to: Canada\nBill to: United States\n"
                        "Requested country of origin: Canada\nCountry of origin (proposed): Mexico\n"
                        "Country of origin: Canada?\nOrigine : inconnue, expédiée du Canada\n"
                        "Country of origin: USA 40%\nCountry of origin:\nJapon\n",
        "brief.txt": "Atelier Merle Inc.\nB93\n• Pays de fabrication : Brésil\n",
        "mill.txt": "Atelier Merle Inc.\nMILL TEST REPORT\nOrigin\nNot manufactured in Canada\nHeat # T3340\n",
    }
    for name, text in documents.items():
        (vault / name).write_text(text, encoding="utf-8")
    cfg = Config(product_line="WK-8", vault_paths=[vault], db_path=tmp_path / "workspace.db",
                 supplier_aliases={"Merle": "MER"})
    with closing(connect(cfg.db_path)) as db:
        ingest(db, [vault])
        extract_all(db, cfg)
        reconcile(db, cfg, {})
        actual = {r["component_item"]: r["origin_country"] for r in db.execute("SELECT * FROM inputs")}
        assert actual == {"XC75": "JP", "B93": "BR", "P3": None}
        flags = db.execute("SELECT subject_ref FROM flags WHERE kind='UNKNOWN_ORIGIN'").fetchall()
        assert [f[0] for f in flags] == ["P3"]
        claims = db.execute(
            "SELECT c.*,d.path FROM active_claims c JOIN docs d ON d.id=c.doc_id WHERE predicate IN "
            "('origin_country','origin_mill_location','invoice_item_country','mill_manufacture_country')").fetchall()
        assert {(r["path"], r["value"]) for r in claims} == {
            ("supplier.txt", "JP"), ("supplier.txt", "BR"), ("brief.txt", "BR")}
        assert all(r["quote"] in documents[r["path"]] and r["page"] == 1 for r in claims)

        # Rebuild a database indexed by the old permissive reader. Keep the human
        # decision intact and stop an unsupported machine proposal affecting this part.
        doc = db.execute("SELECT * FROM docs WHERE path='requests.txt'").fetchone()
        meta = json.loads(doc["meta_json"])
        meta.pop("origin_parser_version")
        db.execute("UPDATE docs SET meta_json=? WHERE id=?", (json.dumps(meta), doc["id"]))
        db.executemany("INSERT INTO claims(doc_id,page,subject_type,subject_ref,predicate,value,quote,status,reviewed_by)"
                       " VALUES(?,1,'doc',?,'origin_country',?,?,?,?)", [
                           (doc["id"], str(doc["id"]), "CA", "Country of origin: Canada?", "proposed", None),
                           (doc["id"], str(doc["id"]), "US", "Country of origin: USA 40%", "rejected", "riley"),
                       ])
        extract_all(db, cfg)
        extract_all(db, cfg)
        assert [tuple(r) for r in db.execute(
            "SELECT value,status,reviewed_by FROM claims WHERE doc_id=? AND predicate='origin_country' ORDER BY id",
            (doc["id"],))] == [("CA", "rejected", "source-validation"), ("US", "rejected", "riley")]
        # A reviewer can decline a parseable but irrelevant declaration. Re-running
        # extraction must not create a fresh active copy of that same origin.
        db.execute("UPDATE claims SET status='rejected',reviewed_by='riley' WHERE predicate='origin_country'"
                   " AND doc_id=(SELECT id FROM docs WHERE path='brief.txt')")
        extract_all(db, cfg, force=True)
        assert db.execute("SELECT COUNT(*) FROM active_claims WHERE predicate='origin_country'"
                          " AND doc_id=(SELECT id FROM docs WHERE path='brief.txt')").fetchone()[0] == 0
