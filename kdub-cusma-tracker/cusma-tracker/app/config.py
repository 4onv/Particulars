"""Configuration loading. Config lives in config.json next to the package parent.

Vault paths are resolved relative to the project root (the directory containing
config.json) so the app behaves identically from any working directory.
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_CONFIG_PATH = PROJECT_ROOT / "config.json"

DEFAULTS = {
    "workspace_name": "",
    "vault_paths": [],
    "product_line": "BRK-2200",
    "db_path": "data/tracker.db",
    "llm": {
        "provider": "mock",
        "base_url": "",
        "model": "",
        "api_key_env": "LLM_API_KEY",
        "temperature": 0,
        "max_retries": 2,
    },
    "fx": {"USD_CAD": None},
    "stale_days_threshold": 180,
    "server": {"host": "127.0.0.1", "port": 8000, "record_review_ip": False},
}


@dataclass
class Config:
    vault_paths: list = field(default_factory=list)
    product_line: str = "BRK-2200"
    db_path: Path = PROJECT_ROOT / "data" / "tracker.db"
    llm: dict = field(default_factory=lambda: dict(DEFAULTS["llm"]))
    fx: dict = field(default_factory=lambda: {"USD_CAD": None})
    stale_days_threshold: int = 180
    server: dict = field(default_factory=lambda: dict(DEFAULTS["server"]))
    workspace_name: str = ""
    bom_columns: dict = field(default_factory=dict)
    supplier_aliases: dict = field(default_factory=dict)


def _merge(base: dict, over: dict) -> dict:
    out = dict(base)
    for k, v in over.items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _merge(out[k], v)
        else:
            out[k] = v
    return out


def load_config(path: str | Path | None = None) -> Config:
    cfg_path = Path(path) if path else DEFAULT_CONFIG_PATH
    raw = json.loads(cfg_path.read_text(encoding="utf-8")) if cfg_path.exists() else {}
    merged = _merge(DEFAULTS, raw)

    root = cfg_path.parent
    vaults = []
    for v in merged.get("vault_paths", []):
        p = Path(str(v))
        if not p.is_absolute():
            p = (root / p).resolve()
        vaults.append(p)

    db = Path(str(merged["db_path"]))
    if not db.is_absolute():
        db = root / db

    return Config(
        vault_paths=vaults,
        product_line=merged["product_line"],
        db_path=db,
        llm=merged["llm"],
        fx=merged.get("fx", {"USD_CAD": None}),
        stale_days_threshold=int(merged.get("stale_days_threshold", 180)),
        server=merged.get("server", DEFAULTS["server"]),
        workspace_name=(merged.get("workspace_name") or "").strip(),
        bom_columns=merged.get("bom_columns", {}),
        supplier_aliases=merged.get("supplier_aliases", {}),
    )
