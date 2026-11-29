"""SQLite evidence store. The claim is the core record; everything downstream
(inputs, flags, RVC snapshots, the UI, exports) is a view over claims.

Schema notes:
- claims.quote/page attach every proposed value to its source document.
- claims.status in (proposed, approved, rejected) - AI only ever proposes.
- doc-level claims use subject_type='doc' and subject_ref=str(doc.id);
  entity claims use the entity key (vendor_code, component_item, invoice_no...).
- flags are derived facts: rebuildable at any time. acknowledge/resolve states
  are preserved across rebuilds by matching (kind, subject_ref, message).
"""
from __future__ import annotations

import json
import math
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

SCHEMA_VERSION = 3
SCHEMA = """
CREATE TABLE IF NOT EXISTS docs (
  id INTEGER PRIMARY KEY,
  path TEXT NOT NULL,
  abs_path TEXT,
  sha256 TEXT NOT NULL,
  kind TEXT,
  language TEXT,
  pages INTEGER DEFAULT 1,
  size_bytes INTEGER,
  duplicate_of INTEGER,
  ingested_at TEXT,
  meta_json TEXT DEFAULT '{}'
);
CREATE TABLE IF NOT EXISTS claims (
  id INTEGER PRIMARY KEY,
  doc_id INTEGER NOT NULL,
  page INTEGER DEFAULT 1,
  quote TEXT,
  subject_type TEXT NOT NULL,
  subject_ref TEXT NOT NULL,
  predicate TEXT NOT NULL,
  value TEXT,
  value_type TEXT DEFAULT 'text',
  language TEXT DEFAULT 'en',
  confidence TEXT DEFAULT 'medium',
  status TEXT DEFAULT 'proposed',
  note TEXT DEFAULT '',
  created_at TEXT,
  reviewed_at TEXT,
  reviewed_by TEXT
);
CREATE TABLE IF NOT EXISTS supplier_responses (
  doc_id INTEGER PRIMARY KEY REFERENCES docs(id),
  product_line TEXT NOT NULL,
  component TEXT NOT NULL,
  source_claim_id INTEGER NOT NULL REFERENCES claims(id),
  title TEXT NOT NULL,
  claim_id INTEGER UNIQUE REFERENCES claims(id)
);
CREATE INDEX IF NOT EXISTS idx_response_request
  ON supplier_responses(product_line, component, source_claim_id, doc_id);
CREATE TABLE IF NOT EXISTS supplier_followups (
  product_line TEXT NOT NULL,
  component TEXT NOT NULL,
  source_claim_id INTEGER NOT NULL REFERENCES claims(id),
  sent_on TEXT NOT NULL,
  follow_up_on TEXT,
  PRIMARY KEY(product_line, component, source_claim_id)
);
CREATE TABLE IF NOT EXISTS suppliers (
  id INTEGER PRIMARY KEY,
  vendor_code TEXT UNIQUE,
  name TEXT,
  normalized_name TEXT,
  country TEXT,
  currency TEXT,
  provenance TEXT DEFAULT ''
);
CREATE TABLE IF NOT EXISTS inputs (
  id INTEGER PRIMARY KEY,
  product_line TEXT,
  component_item TEXT UNIQUE,
  description TEXT,
  qty_per REAL,
  uom TEXT,
  std_cost REAL,
  ext_std_cost REAL,
  currency TEXT,
  vendor_code TEXT,
  supplier_id INTEGER,
  revision TEXT,
  eff_date TEXT,
  status TEXT DEFAULT 'unknown',
  origin_country TEXT,
  evidence_json TEXT DEFAULT '[]'
);
CREATE TABLE IF NOT EXISTS hs_suggestions (
  id INTEGER PRIMARY KEY,
  subject_ref TEXT,
  hs_code TEXT,
  description TEXT,
  rationale TEXT DEFAULT '',
  source TEXT DEFAULT 'seed',
  status TEXT DEFAULT 'proposed',
  created_at TEXT,
  reviewed_at TEXT,
  reviewed_by TEXT
);
CREATE TABLE IF NOT EXISTS flags (
  id INTEGER PRIMARY KEY,
  kind TEXT NOT NULL,
  severity TEXT DEFAULT 'info',
  subject_type TEXT DEFAULT '',
  subject_ref TEXT DEFAULT '',
  message TEXT NOT NULL,
  evidence_doc_id INTEGER,
  evidence_claim_id INTEGER,
  status TEXT DEFAULT 'open',
  created_at TEXT,
  resolved_at TEXT
);
CREATE TABLE IF NOT EXISTS rvc_runs (
  id INTEGER PRIMARY KEY,
  created_at TEXT,
  fx_usd_cad REAL,
  fx_source TEXT,
  snapshot_json TEXT
);
CREATE TABLE IF NOT EXISTS flag_documents (
  flag_id INTEGER NOT NULL REFERENCES flags(id) ON DELETE CASCADE,
  doc_id INTEGER NOT NULL REFERENCES docs(id) ON DELETE CASCADE,
  PRIMARY KEY (flag_id, doc_id)
);
CREATE INDEX IF NOT EXISTS idx_flag_documents_doc ON flag_documents(doc_id, flag_id);
CREATE TABLE IF NOT EXISTS audit_log (
  id INTEGER PRIMARY KEY,
  ts TEXT,
  actor TEXT,
  action TEXT,
  entity_type TEXT,
  entity_id TEXT,
  before_json TEXT,
  after_json TEXT
);
CREATE TABLE IF NOT EXISTS llm_cache (
  key TEXT PRIMARY KEY,
  response TEXT,
  created_at TEXT
);
CREATE TABLE IF NOT EXISTS kv (
  k TEXT PRIMARY KEY,
  v TEXT
);
CREATE INDEX IF NOT EXISTS idx_claims_subject ON claims(subject_type, subject_ref);
CREATE INDEX IF NOT EXISTS idx_claims_doc ON claims(doc_id);
CREATE INDEX IF NOT EXISTS idx_flags_status ON flags(status);
CREATE VIEW IF NOT EXISTS active_claims AS
SELECT c.* FROM claims c JOIN docs d ON d.id = c.doc_id
WHERE c.status != 'rejected' AND d.duplicate_of IS NULL;
"""


def now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def connect(db_path: str | Path) -> sqlite3.Connection:
    db_path = Path(db_path)
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(db_path))
    conn.row_factory = sqlite3.Row
    try:
        conn.execute("PRAGMA foreign_keys = ON")
        version = conn.execute("PRAGMA user_version").fetchone()[0]
        if version < SCHEMA_VERSION:
            conn.executescript(f"BEGIN IMMEDIATE;\n{SCHEMA}")
            if version < 2 and conn.execute("SELECT 1 FROM flags LIMIT 1").fetchone():
                # Recover relationships recorded before findings had a document index.
                from .reconcile import backfill_flag_documents
                backfill_flag_documents(conn)
            conn.execute(f"PRAGMA user_version={SCHEMA_VERSION}")
            conn.commit()
    except Exception:
        conn.close()
        raise
    return conn


def audit(conn: sqlite3.Connection, actor: str, action: str,
          entity_type: str = "", entity_id: str = "",
          before: dict | None = None, after: dict | None = None, *, commit: bool = True) -> None:
    conn.execute(
        "INSERT INTO audit_log (ts, actor, action, entity_type, entity_id, before_json, after_json)"
        " VALUES (?, ?, ?, ?, ?, ?, ?)",
        (now(), actor, action, entity_type, str(entity_id),
         json.dumps(before, ensure_ascii=False) if before is not None else None,
         json.dumps(after, ensure_ascii=False) if after is not None else None),
    )
    if commit:
        conn.commit()


def kv_set(conn: sqlite3.Connection, key: str, value: str, *, commit: bool = True) -> None:
    conn.execute("INSERT INTO kv (k, v) VALUES (?, ?)"
                 " ON CONFLICT(k) DO UPDATE SET v = excluded.v", (key, value))
    if commit:
        conn.commit()


def flag_review_history(conn, *, flag_id=None, include_peer_ip=False):
    """For a current finding, include only decisions since its creation. Only the local CLI requests IPs."""
    network = "json_extract(a.after_json, '$.peer_ip')" if include_peer_ip else "NULL"
    on_flag = " AND f.id=?" if flag_id is not None else ""
    histories = {}
    for fid, status, timestamp, address in conn.execute(
            f"SELECT f.id, substr(a.action, 6), a.ts, {network} FROM audit_log a JOIN flags f"
            " ON a.entity_id=CAST(f.id AS TEXT) AND (f.created_at IS NULL OR a.ts>=f.created_at)"
            " WHERE a.entity_type='flag' AND a.action IN ('flag:confirmed','flag:acknowledged',"
            "'flag:resolved','flag:dismissed','flag:open')" + on_flag + " ORDER BY a.id",
            (flag_id,) if flag_id is not None else ()):
        event = {"status": status, "reviewed_at": timestamp, "source": "server"}
        if include_peer_ip and address:
            event["peer_ip"] = address
        histories.setdefault(fid, []).append(event)
    return histories


def kv_get(conn: sqlite3.Connection, key: str, default: str | None = None) -> str | None:
    row = conn.execute("SELECT v FROM kv WHERE k = ?", (key,)).fetchone()
    return row["v"] if row else default


def usd_cad_rate(conn: sqlite3.Connection, fx: dict):
    for value, source in ((kv_get(conn, "fx_usd_cad"), "recorded decision"), (fx.get("USD_CAD"), "config")):
        try:
            rate = float(value)
        except (TypeError, ValueError):
            continue
        if math.isfinite(rate) and rate > 0:
            return rate, source
    return None, None
