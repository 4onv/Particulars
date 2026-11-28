import json

import pytest

from app.config import Config, PROJECT_ROOT
from app.db import connect
from app.extract import extract_all
from app.ingest import ingest
from app.reconcile import reconcile
from tests.fixtures import build_vault


@pytest.fixture
def env(tmp_path):
    vault = build_vault(tmp_path / "vault")
    cfg = Config(vault_paths=[vault], db_path=tmp_path / "tracker.db")
    conn = connect(cfg.db_path)
    try:
        ingest(conn, cfg.vault_paths)
        extract_all(conn, cfg)
        rules = json.loads((PROJECT_ROOT / "rules.json").read_text(encoding="utf-8"))
        reconcile(conn, cfg, rules)
        yield conn, cfg
    finally:
        conn.close()
