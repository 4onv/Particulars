"""CLI entry point.

  python -m app ingest [--vault PATH]   walk vault(s) into the evidence store
  python -m app extract                 run claim extraction (MockLLM by default)
  python -m app reconcile               rebuild entities, statuses and flags
  python -m app calc                    RVC worksheet snapshot
  python -m app pipeline                ingest + extract + reconcile + calc
  python -m app demo                    pipeline + exports + printed summary
  python -m app export                  write dossier JSON/CSV
  python -m app serve                   launch the review UI (http://127.0.0.1:8000)
  python -m app review-history --flag 4  inspect decisions and recorded connection IPs locally
  python -m app reset                   back up the database and start fresh
"""
from __future__ import annotations

import argparse
import json
import sqlite3
import sys
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

from . import APP_NAME, DISCLAIMER
from .config import load_config
from .db import connect, flag_review_history


def _fmt_flags(conn) -> None:
    rows = conn.execute(
        "SELECT * FROM flags WHERE status = 'open'"
        " ORDER BY CASE severity WHEN 'high' THEN 0 WHEN 'medium' THEN 1"
        " WHEN 'low' THEN 2 ELSE 3 END, id").fetchall()
    by_kind: dict[str, int] = {}
    for r in conn.execute("SELECT kind, COUNT(*) AS n FROM flags GROUP BY kind ORDER BY n DESC"):
        by_kind[r["kind"]] = r["n"]
    print(f"\n  FLAGS: {len(rows)} open")
    print("  " + "  ".join(f"{k}x{v}" for k, v in by_kind.items()))
    print("  " + "-" * 76)
    for r in rows:
        sev = r["severity"].upper()
        print(f"  [{sev:<6}] {r['kind']}: {r['message']}")


def _fmt_snapshot(conn) -> None:
    row = conn.execute("SELECT snapshot_json FROM rvc_runs ORDER BY id DESC LIMIT 1").fetchone()
    if not row:
        print("  (no rvc snapshot yet - run calc)")
        return
    s = json.loads(row["snapshot_json"])
    rvc = s["rvc"]
    fx = s["fx"]
    print(f"\n  RVC WORKSHEET  (fx basis: {fx['basis']})")
    for method in ("transaction_value", "net_cost"):
        m = rvc[method]
        th = f" vs illustrative {m['threshold']}% threshold" if m["threshold"] else ""
        print(f"  {m['formula']}")
        print(f"    floor {m['floor']}% | after-approvals {m['mid']}% | ceiling {m['ceiling']}%{th}")
    ca = s["canadian_content"]
    print(f"  Canadian content: floor {ca['floor']}% .. ceiling {ca['ceiling']}%"
          f"  (CA certain {ca['ca_floor_value']} of {ca['materials_total_cad']} CAD materials)")
    if s["unresolved"]:
        print("  UNRESOLVED GAPS (the honest result):")
        for u in s["unresolved"]:
            print(f"    - {u}")
    if s["sensitivity"]:
        print("  CLOSE-THESE-GAPS-FIRST (sensitivity):")
        for e in s["sensitivity"][:5]:
            parts = []
            if e.get("rvc_floor_gain"):
                parts.append(f"RVC floor +{e['rvc_floor_gain']} pts")
            if e.get("ca_gain"):
                parts.append(f"CA content +{e['ca_gain']} pts")
            print(f"    - {e['component']}: {'; '.join(parts)}")
    rev = s["review_state"]
    print(f"  REVIEW: {rev['approved']} approved / {rev['proposed']} pending"
          f" / {rev['rejected']} rejected claims")
    print(f"  {s['phrasing_note']}")


def reset_database(db: Path):
    """Keep a consistent copy, including committed WAL pages, before clearing the workspace."""
    if not db.is_file():
        return
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    backup = db.with_name(f"{db.stem}-backup-{stamp}-{uuid4().hex[:10]}{db.suffix}")
    with closing(sqlite3.connect(db)) as writer, writer:
        writer.execute("BEGIN IMMEDIATE")
        with closing(sqlite3.connect(db)) as reader, closing(sqlite3.connect(backup)) as saved:
            reader.backup(saved)
        objects = writer.execute(
            "SELECT type, name FROM sqlite_master WHERE type IN ('table', 'view') "
            "AND name NOT GLOB 'sqlite_*' ORDER BY type DESC").fetchall()
        for kind, name in objects:
            quoted = name.replace('"', '""')
            writer.execute(f'DROP {kind} "{quoted}"')
        writer.execute("PRAGMA user_version=0")
    print(f"Previous workspace saved to {backup}")


def main(argv=None):
    p = argparse.ArgumentParser(prog=APP_NAME, description=DISCLAIMER)
    p.add_argument("--config", help="path to config.json")
    p.add_argument("--db", help="override database path")
    p.add_argument("--vault", help="override vault path (repeatable)", action="append")
    p.add_argument("--fresh", action="store_true", help="back up and clear the database first")
    p.add_argument("command", help="ingest|extract|reconcile|calc|pipeline|demo|export|serve|review-history|reset")
    p.add_argument("--flag", type=int, help="flag ID for review-history")
    args = p.parse_args(argv)
    if args.command == "review-history" and (args.flag is None or args.flag < 1):
        p.error("review-history requires a positive --flag ID")

    if args.config and not Path(args.config).is_file():
        p.error(f"Workspace configuration file does not exist: {args.config}")
    cfg = load_config(args.config)
    if args.db:
        cfg.db_path = Path(args.db)
    if args.vault:
        cfg.vault_paths = [Path(v) for v in args.vault]
    rules_dir = Path(args.config).parent if args.config else Path(__file__).resolve().parent.parent
    rules_path = rules_dir / "rules.json"
    # New workspaces can review sources before supplying product-specific trade rules.
    rules = json.loads(rules_path.read_text(encoding="utf-8")) if rules_path.is_file() else {}

    print(f"{APP_NAME} - {DISCLAIMER}")

    if args.fresh or args.command == "reset":
        reset_database(Path(cfg.db_path))
    if args.command == "reset":
        print("Workspace ready for a fresh run.")
        return 0
    conn = connect(cfg.db_path)

    if args.command == "review-history":
        with closing(conn):
            rows = flag_review_history(conn, flag_id=args.flag, include_peer_ip=True).get(args.flag, [])
        print(f"Decision history for flag #{args.flag} (UTC)")
        for event in rows:
            print(f"  {event['reviewed_at']}  {event['status']}  {event.get('peer_ip', 'IP not recorded')}")
        if not rows:
            print("  No decisions recorded.")
        return 0

    if args.command in ("ingest", "pipeline", "demo"):
        from .ingest import ingest
        stats = ingest(conn, cfg.vault_paths)
        print(f"  ingest: {stats['docs']} docs, {stats['duplicates']} duplicates, "
              f"{stats['unchanged']} unchanged, {stats['sensitive']} sensitive-quarantined, "
              f"{stats['unavailable']} skipped (deps)")

    if args.command in ("extract", "pipeline", "demo"):
        from .extract import extract_all
        stats = extract_all(conn, cfg, actor="cli")
        print(f"  extract: {stats['extracted_docs']} docs -> {stats['claims']} proposed claims "
              f"({stats['skipped_sensitive']} sensitive skipped)")

    if args.command in ("reconcile", "pipeline", "demo"):
        from .reconcile import reconcile
        stats = reconcile(conn, cfg, rules)
        print(f"  reconcile: {stats['inputs']} inputs, {stats['flags']} flags")

    if args.command in ("calc", "pipeline", "demo"):
        from .calc import run_calc
        snapshot = run_calc(conn, cfg, rules)
        print(f"  calc: snapshot stored (fx resolved: {snapshot['fx']['resolved']})")

    if args.command in ("export", "demo"):
        from .export import export_dossier
        files = export_dossier(conn, rules, Path(cfg.db_path).parent / "exports")
        print(f"  export: {files['json']}")
        print(f"          {files['csv']}")

    if args.command == "demo":
        _fmt_flags(conn)
        _fmt_snapshot(conn)
        print("\n  Next: python -m app serve  -> http://127.0.0.1:8000 (review, then export)")
    elif args.command == "calc":
        _fmt_snapshot(conn)
    elif args.command == "reconcile":
        _fmt_flags(conn)

    if args.command == "serve":
        conn.close()
        try:
            import uvicorn
        except ImportError:
            print("uvicorn/fastapi not installed. Run: pip install -r requirements.txt")
            return 2
        from .server import create_app
        app = create_app(cfg, rules=rules)
        uvicorn.run(app, host=cfg.server.get("host", "127.0.0.1"),
                    port=int(cfg.server.get("port", 8000)), proxy_headers=cfg.server.get("record_review_ip") is not True)
        return 0

    conn.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
