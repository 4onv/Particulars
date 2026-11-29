"""Exercise the same review, worksheet and export endpoints a reviewer uses."""
import csv
import io
import json

import pytest
from fastapi.testclient import TestClient

from app.config import Config
from app.ingest import ingest
from app.readings import catalog, fingerprint, reading
from app.server import create_app


@pytest.fixture
def client(env):
    _, cfg = env
    with TestClient(create_app(cfg), follow_redirects=False) as http:
        assert http.post("/pipeline/rebuild").status_code == 303
        yield http


def boltamer_claim(conn):
    return conn.execute(
        "SELECT c.* FROM claims c JOIN docs d ON c.doc_id=d.id WHERE"
        " c.predicate='origin_country' AND d.path LIKE '%Boltamer%'").fetchone()


def test_review_queue_separates_open_file_notes_from_work(env, client):
    from lxml import html

    conn, _ = env
    open_count, notes = conn.execute(
        "SELECT SUM(severity!='info'), SUM(severity='info') FROM flags WHERE status='open'").fetchone()
    assert open_count and notes
    for queue, count in (("open", open_count), ("notes", notes), ("all", open_count + notes)):
        page = html.fromstring(client.get("/flags", params={"status": queue}).text)
        assert len(page.xpath("//details[@data-flag-id and not(@hidden)]")) == count
        assert int(page.xpath("//a[@aria-current='page' and @data-flag-filter]/span/text()")[0]) == count
    dashboard = html.fromstring(client.get("/").text)
    assert int(dashboard.xpath("//strong[@data-open-flag-count]/text()")[0]) == open_count
    assert client.get("/export/latest/json").json()["review_queue"] == {
        "needs_review": open_count, "file_notes": notes, "all_findings": open_count + notes}


def test_reading_copy_is_private_and_keeps_citation_verbatim(env, client):
    conn, cfg = env
    claim = boltamer_claim(conn)
    doc = conn.execute("SELECT meta_json FROM docs WHERE id=?", (claim["doc_id"],)).fetchone()
    source = json.loads(doc["meta_json"])["pages"][0]
    guide = "Guide privé <uniquement pour la lecture>"
    key = fingerprint(source)
    cfg.db_path.with_suffix(".readings.json").write_text(
        json.dumps({key: {"fr": guide}}), encoding="utf-8")
    response = client.get(f"/doc/{claim['doc_id']}?claim={claim['id']}")
    assert "Guide privé &lt;uniquement pour la lecture&gt;" in response.text
    assert f'<mark id="c{claim["id"]}" class="hl">{claim["quote"]}</mark>' in response.text
    assert reading(catalog(cfg.db_path, sample=True), source).get("fr") != guide
    assert not reading(catalog(cfg.db_path), source + " revised")


def test_followup_keeps_sent_date_and_leaves_dashboard_on_receipt(env, client):
    conn, _ = env
    route = "/evidence-request/PC-ISOPAD-40A"
    claim = client.get(route).context["evidence_request"]["source_claim_id"]
    data = {"source_claim_id": claim, "sent_on": "2026-11-22", "follow_up_on": "2026-11-29"}
    assert client.post(route + "/follow-up/save", data={**data, "source_claim_id": claim + 1}).status_code == 409
    assert client.post(route + "/follow-up/save", data={**data, "follow_up_on": "2026-11-21"}).status_code == 422
    for _ in range(2):
        assert client.post(route + "/follow-up/save", data=data).status_code == 303
    assert conn.execute("SELECT count(*) FROM audit_log WHERE action='evidence:followup'").fetchone()[0] == 1
    assert client.post(route + "/follow-up/save", data={**data, "sent_on": "2026-11-24", "follow_up_on": "2026-12-04"}).status_code == 303
    waiting, = client.get("/").context["supplier_followups"]
    assert waiting["followup"] == {"sent_on": "2026-11-22", "follow_up_on": "2026-12-04"}
    assert client.post(route + "/follow-up/close", data={"source_claim_id": claim}).status_code == 303
    assert not client.get("/").context["supplier_followups"]
    assert client.post(route + "/follow-up/save", data=data).status_code == 303
    assert client.post(route + "/receive", data={"title": "Reply", "text": "Attachment received."}).status_code == 303
    assert not client.get("/").context["supplier_followups"]
    assert client.get(route).context["evidence_request"]["followup"] == {"sent_on": "2026-11-22", "follow_up_on": None}
    assert client.post(route + "/follow-up/save", data=data).status_code == 409


def test_supplier_reply_requires_a_cited_decision_and_survives_rebuild(env, client):
    conn, _ = env
    component = "PC-ISOPAD-40A"
    route = "/evidence-request/" + component
    request = client.get(route).context["evidence_request"]
    assert request["attachment"] == "A-1" and request["invoice"] == "PC-26-0091"
    assert client.get("/evidence-request/HW-FST-KIT-M10").status_code == 404
    def pad():
        return next(i for i in client.get("/export/latest/json").json()["inputs"] if i["component"] == component)

    first = {"title": "Initial reply", "text": "We are looking for the declaration."}
    for _ in range(2):
        assert client.post(route + "/receive", data=first).status_code == 303
    received = client.get(route).context["evidence_request"]
    assert received["stage"] == "received" and pad()["origin_status"] == "unknown"
    assert len(pad()["supplier_responses"]) == 1
    assert not conn.execute("SELECT 1 FROM flags WHERE kind='MISSING_DOCUMENT' AND evidence_claim_id=?",
                            (request["source_claim_id"],)).fetchone()
    quote = "Country of origin: Canada."
    final = {"title": "Attachment A-1", "text": f"Invoice PC-26-0091\nPart {component}\n{quote}"}
    assert client.post(route + "/receive", data=final).status_code == 409
    old_id = received["response"]["doc_id"]
    assert client.post(route + "/receive", data={**final, "previous_doc_id": old_id}).status_code == 303
    new_id = client.get(route).context["evidence_request"]["response"]["doc_id"]
    decision = {"doc_id": new_id, "country": "CA", "quote": quote}
    assert client.post(route + "/verify", data={**decision, "doc_id": old_id}).status_code == 409
    assert client.post(route + "/verify", data={**decision, "quote": "Origin is fictional."}).status_code == 422
    for _ in range(2):
        assert client.post(route + "/verify", data=decision).status_code == 303
    assert client.post("/pipeline/rebuild").status_code == 303
    row = pad()
    assert (row["origin_status"], row["origin_country"]) == ("verified", "CA")
    history = row["supplier_responses"]
    assert [i["current"] for i in history] == [False, True]
    assert history[-1]["quote"] == quote and history[-1]["text"] == final["text"]
    assert history[-1]["reviewed_by"] == "web-ui" and history[-1]["invoice_quote"] == request["source_quote"]
    assert client.post(f"/claim/{history[-1]['claim_id']}/reject").status_code == 303
    assert pad()["origin_status"] == "unknown"


def test_empty_workspace_and_document_routes(tmp_path):
    with TestClient(create_app(Config(db_path=tmp_path / "new.db"))) as http:
        assert "No material inputs yet" in http.get("/").text
        assert "No bill of materials yet" in http.get("/worksheet").text
        assert "<h1>Document vault</h1>" in http.get("/docs").text
        assert "Swagger UI" in http.get("/api/docs").text
        assert http.get("/doc/999").status_code == 404
        assert http.get("/input/missing").status_code == 404
        assert http.get("/export").status_code == 200
        assert http.get("/export/latest/json").json()["inputs"] == []
        assert http.get("/export/latest/pdf").status_code == 404


def test_review_refreshes_dossier_and_worksheet_on_every_decision(env, client):
    conn, _ = env
    claim = boltamer_claim(conn)
    dossier = "/export/latest/json"
    assert client.get(dossier).json()["rvc_snapshot"]["rvc"]["transaction_value"]["floor"] == 87.51
    for action, status, origin, floor in (
        ("approve", "verified", "US", 92.25),
        ("reject", "unknown", None, 87.51),
        ("repropose", "declared", "US", 87.51),
    ):
        url = f"/claim/{claim['id']}/{action}"
        assert client.post(url, headers={"referer": "http://testserver/input/HW-FST-KIT-M10"}).headers["location"] == "/input/HW-FST-KIT-M10"
        assert client.post(url).status_code == 303
        data = client.get(dossier).json()
        item = next(i for i in data["inputs"] if i["component"] == "HW-FST-KIT-M10")
        assert (item["origin_status"], item["origin_country"]) == (status, origin)
        assert data["rvc_snapshot"]["rvc"]["transaction_value"]["floor"] == floor
        assert data["review_state"] == data["rvc_snapshot"]["review_state"]
        assert f"{floor}%" in client.get("/worksheet").text
    assert conn.execute("SELECT count(*) FROM audit_log WHERE action='claim:approved'").fetchone()[0] == 1
    assert client.post("/claim/99999/approve").status_code == 404
    target = client.post(url, headers={"referer": "https://elsewhere.example/worksheet"})
    assert target.headers["location"] == "/"


def test_citations_belong_to_the_source_page(env, client):
    conn, _ = env
    claim = boltamer_claim(conn)
    other_doc = conn.execute("SELECT id FROM docs WHERE id!=? LIMIT 1", (claim["doc_id"],)).fetchone()[0]
    mark = f'<mark id="c{claim["id"]}"'
    assert mark in client.get(f"/doc/{claim['doc_id']}?claim={claim['id']}").text
    assert mark not in client.get(f"/doc/{other_doc}?claim={claim['id']}").text


def test_flag_review_is_reversible_and_does_not_assign_origin(env, client):
    conn, _ = env
    flag = conn.execute("SELECT id FROM flags WHERE kind='CONFLICT_ORIGIN'").fetchone()[0]
    decisions = []
    for action, status in [("confirm", "confirmed"), ("resolve", "resolved"), ("reopen", "open"),
                           ("dismiss", "dismissed"), ("reopen", "open")]:
        location = f"/flags?status={status}#flag-{flag}"
        assert client.post(f"/flag/{flag}/{action}").headers["location"] == location
        assert f'id="flag-{flag}"' in client.get(location).text
        assert client.post("/pipeline/rebuild").status_code == 303
        dossier = client.get("/export/latest/json").json()
        finding = next(f for f in dossier["flags"] if f["id"] == flag)
        material = next(i for i in dossier["inputs"] if i["component"] == finding["subject_ref"])
        assert finding["status"] == status and material["origin_status"] == "conflict"
        decisions.append(status)
        assert [e["status"] for e in finding["review_history"]] == decisions
        assert finding["reviewed_at"] == finding["review_history"][-1]["reviewed_at"]
        assert all(e["reviewed_at"].endswith("Z") and e["source"] == "server" for e in finding["review_history"])
        assert dossier["rvc_snapshot"]["open_flags"] == sum(f["status"] == "open" for f in dossier["flags"])


def test_connection_ip_is_optional_and_private_to_server_operator(env, capsys):
    from app.__main__ import main

    conn, cfg = env
    flag = conn.execute("SELECT id FROM flags WHERE kind='CONFLICT_ORIGIN'").fetchone()[0]
    peer = "2001:db8::17"
    headers = {"X-Forwarded-For": "192.0.2.28", "Forwarded": "for=192.0.2.28"}
    with TestClient(create_app(cfg), client=(peer, 53000), follow_redirects=False) as http:
        assert http.post(f"/flag/{flag}/confirm", headers=headers).status_code == 303
    cfg.server["record_review_ip"] = True
    # Historical releases could reuse flag IDs. A retired finding's decision must stay out of this one.
    conn.execute("INSERT INTO audit_log(ts, action, entity_type, entity_id, after_json)"
                 " VALUES('2000-01-01T00:00:00Z', 'flag:resolved', 'flag', ?, ?)",
                 (str(flag), json.dumps({"status": "resolved", "peer_ip": "192.0.2.99"})))
    conn.commit()
    with TestClient(create_app(cfg), client=(peer, 53000), follow_redirects=False) as http:
        for _ in range(2):
            assert http.post(f"/flag/{flag}/resolve", headers=headers).status_code == 303
        assert "records the connection IP" in http.get("/flags?status=all").text
    assert main(["--db", str(cfg.db_path), "review-history", "--flag", str(flag)]) == 0
    local_history = capsys.readouterr().out
    assert "confirmed  IP not recorded" in local_history and local_history.count(peer) == 1
    assert "192.0.2.28" not in local_history
    assert "192.0.2.99" not in local_history
    # A device pack built from the same DB keeps the dates and strips connection metadata.
    for demo in (None, {"workspace_key": "device", "device_pack": True}):
        with TestClient(create_app(cfg, public_demo=demo)) as http:
            html = http.get("/flags?status=all").text
            dossier = http.get("/export/latest/json")
            assert peer not in html + dossier.text and "peer_ip" not in dossier.text
            assert "data-review-time=" in html
            history = next(f for f in dossier.json()["flags"] if f["id"] == flag)["review_history"]
            assert [e["status"] for e in history] == ["confirmed", "resolved"]


def test_failed_recalculation_rolls_back_the_decision(env, client, monkeypatch):
    conn, _ = env
    claim = boltamer_claim(conn)
    before = client.get("/export/latest/json").json()

    def unavailable(*args, **kwargs):
        raise RuntimeError("calculation interrupted")

    monkeypatch.setattr("app.server.run_calc", unavailable)
    with pytest.raises(RuntimeError, match="calculation interrupted"):
        client.post(f"/claim/{claim['id']}/approve")
    after = client.get("/export/latest/json").json()
    for key in ("review_state", "inputs", "flags", "rvc_snapshot"):
        assert after[key] == before[key]
    assert conn.execute("SELECT count(*) FROM audit_log WHERE action='claim:approved'").fetchone()[0] == 0


def test_fx_flag_and_classification_decisions_survive_a_rebuild(env, client):
    conn, _ = env
    flag = conn.execute("SELECT id FROM flags WHERE kind='CONFLICT_ORIGIN'").fetchone()[0]
    hs = conn.execute("SELECT h.* FROM hs_suggestions h JOIN inputs i ON i.component_item=h.subject_ref"
                      " ORDER BY h.id LIMIT 1").fetchone()
    finished = conn.execute("SELECT * FROM hs_suggestions WHERE subject_ref='BRK-2200'").fetchone()
    assert f"/hs/{finished['id']}/confirm" in client.get("/worksheet").text
    assert client.post(f"/hs/{finished['id']}/confirm").status_code == 303
    for _ in range(2):
        assert client.post(f"/flag/{flag}/acknowledge").status_code == 303
        assert client.post(f"/hs/{hs['id']}/reject").status_code == 303
    for invalid in ["0", "-1", "nan", "inf"]:
        assert client.post("/worksheet/fx", data={"rate": invalid}).status_code == 422
    assert client.post("/worksheet/fx", data={"rate": "1.30"}).status_code == 303
    data = client.get("/export/latest/json").json()
    assert data["rvc_snapshot"]["fx"]["usd_cad"] == 1.3
    assert data["product_hs_suggestions"][0]["status"] == "confirmed"
    assert data["rvc_snapshot"]["open_flags"] == sum(f["status"] == "open" for f in data["flags"])
    assert all(f["kind"] != "CURRENCY_GAP" for f in data["flags"])
    assert conn.execute("SELECT status FROM flags WHERE id=?", (flag,)).fetchone()[0] == "acknowledged"
    assert conn.execute("SELECT status FROM hs_suggestions WHERE id=?", (hs["id"],)).fetchone()[0] == "rejected"
    assert conn.execute("SELECT count(*) FROM audit_log WHERE action='flag:acknowledged'").fetchone()[0] == 1
    assert conn.execute("SELECT count(*) FROM audit_log WHERE action='hs:rejected'").fetchone()[0] == 1
    res = client.get("/export/latest/csv")
    assert res.headers["content-disposition"].endswith('particulars-dossier.csv"')
    rows = {row["component"]: row for row in csv.DictReader(io.StringIO(res.text))}
    assert hs["hs_code"] not in rows[hs["subject_ref"]]["hs_pending"]
    assert "CONFLICT_ORIGIN" not in rows["RM-STL-HR-476"]["open_flags"]


def test_confirmed_overseas_origin_stays_out_of_all_scenarios(env, client):
    conn, _ = env
    claim = boltamer_claim(conn)
    conn.execute("UPDATE claims SET value='JP' WHERE id=?", (claim["id"],))
    conn.commit()
    assert client.post(f"/claim/{claim['id']}/approve").status_code == 303
    snap = client.get("/export/latest/json").json()["rvc_snapshot"]
    item = next(c for c in snap["inputs"] if c["component"] == "HW-FST-KIT-M10")
    assert item["origin"] == "JP" and not item["counts_floor"]
    bounds = snap["rvc"]["transaction_value"]
    assert bounds["floor"] <= bounds["mid"] <= bounds["ceiling"] < 100
    assert all(s["component"] != item["component"] for s in snap["sensitivity"])


def test_missing_price_evidence_and_unrelated_assemblies(env, client):
    conn, _ = env
    # Both assemblies can order the same part in the same BOM document.
    conn.execute("""INSERT INTO claims (doc_id, page, quote, subject_type, subject_ref,
                   predicate, value, note) SELECT doc_id, page, quote || ' OTHER',
                   subject_type, subject_ref, predicate,
                   CASE predicate WHEN 'parent_item' THEN 'OTHER' ELSE '9999' END, note
                   FROM claims WHERE subject_type='bom_line' AND subject_ref='HW-FST-KIT-M10'
                   AND predicate IN ('parent_item','ext_std_cost')""")
    conn.execute("UPDATE claims SET status='rejected' WHERE subject_type='costsheet'"
                 " AND subject_ref='direct_labour' AND predicate='amount'")
    conn.commit()
    assert client.post("/pipeline/rebuild").status_code == 303
    snap = client.get("/export/latest/json").json()["rvc_snapshot"]
    assert snap["rvc"]["net_cost"]["floor"] is None
    assert snap["rvc"]["transaction_value"]["floor"] == 87.51
    conn.execute("UPDATE claims SET status='rejected' WHERE subject_type='bom_line'"
                 " AND subject_ref='HW-FST-KIT-M10' AND predicate IN ('ext_std_cost','std_cost')")
    conn.commit()
    assert client.post("/pipeline/rebuild").status_code == 303
    assert "Cost evidence is missing" in client.get("/").text
    assert client.get("/export/latest/json").json()["rvc_snapshot"]["materials_total_cad"] is None


def test_ingesting_an_unchanged_vault_keeps_document_ids(env):
    conn, cfg = env
    before = conn.execute("SELECT id, sha256, duplicate_of FROM docs ORDER BY id").fetchall()
    stats = ingest(conn, cfg.vault_paths)
    assert stats["docs"] == stats["duplicates"] == 0
    assert stats["unchanged"] == len(before)
    assert conn.execute("SELECT id, sha256, duplicate_of FROM docs ORDER BY id").fetchall() == before
