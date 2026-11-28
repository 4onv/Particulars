import json
from contextlib import closing

from app.config import Config
from app.country_report import country_report
from app.db import connect
from app.extract import extract_all
from app.ingest import ingest
from app.reconcile import reconcile


def report(conn, product):
    inputs = [dict(row) for row in conn.execute(
        "SELECT i.*, s.name AS supplier_name FROM inputs i LEFT JOIN suppliers s ON s.id=i.supplier_id"
        " WHERE product_line=?", (product,))]
    return country_report(conn, product, inputs)


def test_origin_report_keeps_conflicts_drafts_and_requests_distinct(env):
    conn, cfg = env
    analysis = report(conn, cfg.product_line)
    documented = {g["code"]: g for g in analysis["groups"]}
    assert analysis["total"] == 6 and analysis["documented_count"] == 2
    assert {k: v["count"] for k, v in documented.items()} == {"CA": 1, "MX": 0, "US": 1, "conflict": 1, "unknown": 3}
    steel, = documented["conflict"]["rows"]
    assert set(steel["lead_codes"]) == {"CA", "US"} and not steel["documented"]
    assert steel["action_url"].endswith("#compare-sources")
    codes = [s["code"] for s in steel["citations"] if s["eligible"]]
    assert set(codes) == {"CA", "US"}
    pad, = [r for r in documented["unknown"]["rows"] if r["component"] == "PC-ISOPAD-40A"]
    assert pad["action_url"] == "/evidence-request/PC-ISOPAD-40A"
    assert sum(g["count"] for g in analysis["reported_groups"]) == 6
    assert all(s["kind"] != "domicile" for g in analysis["reported_groups"]
               for r in g["rows"] for s in r["citations"])


def test_item_origin_and_unique_supplier_heat_keep_both_links_reviewable(tmp_path):
    vault = tmp_path / "inputs"
    vault.mkdir()
    (vault / "materials.tsv").write_text(
        "Assembly\tComponent\tQuantity\tSupplier\tOrigin\n"
        "Q-1\tBOLT-Q\t2\tFoundry\tUS\nQ-1\tPLATE-Q\t1\tFoundry\tCA\n"
        "Q-1\tWIRE-Q\t1\tFoundry\tMX\n", encoding="utf-8")
    (vault / "names.csv").write_text("vendor_code,vendor_name,country\nV1,Blue Foundry Ltd.,CA\n")
    (vault / "invoice.txt").write_text(
        "Blue Foundry Ltd.\nInvoice No: XY-2026\nItem Code Description Qty Unit Price Total Country of\nOrigin\n"
        "BOLT-Q Hex kit 2 4.00 8.00 USA\n\nPLATE-Q Steel sheet 1 12.00 12.00\nplate heat H91103\nSubtotal 20.00\n")
    (vault / "test.txt").write_text(
        "Blue Foundry Ltd.\nMILL TEST REPORT\nOrigin\nMelted and manufactured in\nCanada\nHeat Number\nH91103\n")
    # A third-party mill repeats a heat. The issuer and exact item must match.
    (vault / "other.txt").write_text(
        "Blue Foundry East Ltd.\nMILL TEST REPORT\nOrigin\nManufactured in China\nHeat Number H91103\n")
    cfg = Config(vault_paths=[vault], product_line="Q-1", db_path=tmp_path / "tracker.db",
                 supplier_aliases={"Foundry": "V1"})
    with closing(connect(cfg.db_path)) as conn:
        ingest(conn, cfg.vault_paths)
        extract_all(conn, cfg)
        count = conn.execute("SELECT COUNT(*) FROM claims").fetchone()[0]
        extract_all(conn, cfg)
        assert conn.execute("SELECT COUNT(*) FROM claims").fetchone()[0] == count
        reconcile(conn, cfg, {})
        analysis = report(conn, "Q-1")
        groups = {g["code"]: g["rows"] for g in analysis["groups"]}
        assert analysis["documented_count"] == 2 and groups["US"][0]["component"] == "BOLT-Q"
        plate, = groups["CA"]
        assert plate["component"] == "PLATE-Q"
        assert {s["kind"] for s in plate["citations"]} >= {"mill", "invoice_heat", "mill_heat"}
        for s in plate["citations"]:
            doc_id = int(s["url"].split("/")[2].split("?")[0])
            original = conn.execute("SELECT meta_json FROM docs WHERE id=?", (doc_id,)).fetchone()[0]
            assert s["quote"] in json.loads(original)["pages"][s["page"] - 1]
        reported = {g["code"]: g["rows"] for g in analysis["reported_groups"]}
        assert reported["MX"][0]["component"] == "WIRE-Q" and not reported["MX"][0]["documented"]
        conn.execute("UPDATE claims SET status='rejected' WHERE predicate='invoice_item_heat'")
        reconcile(conn, cfg, {})
        assert report(conn, "Q-1")["documented_count"] == 1
