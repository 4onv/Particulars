from contextlib import closing

from app.calc import run_calc
from app.config import Config
from app.db import connect


def test_costs_stay_with_their_source_rows_and_keep_subcent_precision(tmp_path):
    cfg = Config(product_line="TEST", db_path=tmp_path / "costs.db")
    with closing(connect(cfg.db_path)) as conn:
        conn.execute("INSERT INTO docs (id, path, sha256) VALUES (1, 'prices.csv', 'a')")
        conn.executemany(
            "INSERT INTO inputs (product_line, component_item, currency, ext_std_cost)"
            " VALUES ('TEST',?,'CAD',0.004)", [("A",), ("B",)])

        def quote_price(quote, predicate, value):
            conn.execute(
                "INSERT INTO claims (doc_id, quote, subject_type, subject_ref, predicate, value)"
                " VALUES (1,?,'costsheet','selling_price_per_unit',?,?)", (quote, predicate, value))

        quote_price("1 USD", "amount", "1.00")
        quote_price("1 USD", "currency", "USD")
        snapshot = run_calc(conn, cfg, {})
        assert snapshot["fx"]["assumed_preview"] == 1.0
        assert snapshot["rvc"]["transaction_value"]["floor"] == 99.2
        assert snapshot["vnm_cad"]["floor"] == snapshot["materials_total_cad"] == 0.01

        quote_price("1 CAD", "amount", "1.00")
        quote_price("1 CAD", "currency", "CAD")
        snapshot = run_calc(conn, cfg, {})
        assert snapshot["rvc"]["transaction_value"]["tv"] is None
        assert snapshot["rvc"]["transaction_value"]["floor"] is None
        assert any("conflicting selling-price" in issue for issue in snapshot["unresolved"])

        # Independent rows that each lack a complete price cannot supply half of one another.
        conn.execute("UPDATE claims SET status='rejected' WHERE (quote='1 USD' AND predicate='currency')"
                     " OR (quote='1 CAD' AND predicate='amount')")
        assert run_calc(conn, cfg, {})["rvc"]["transaction_value"]["tv"] is None
