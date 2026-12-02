"""Common helpers for crossborder-product-selection scripts.

All workspace inputs and generated reports stay outside the skill repository
under SELECT_HOME (defaults to ~/crossborder-select).
"""
from __future__ import annotations

import json
import os
import re
from pathlib import Path

PENDING = "待定"
EXCLUDED = "排除"


def get_home() -> Path:
    raw = os.environ.get("SELECT_HOME", "").strip()
    return Path(raw).expanduser() if raw else Path.home() / "crossborder-select"


def get_snap_root(home: Path | None = None) -> Path:
    raw = os.environ.get("SELECT_SNAP_ROOT", "").strip()
    if raw:
        return Path(raw).expanduser()
    return (home or get_home()) / "snapshots"


def write_private(path: Path, text: str) -> None:
    """Atomic write with 0700 parent dir and 0600 file permissions."""
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        path.parent.chmod(0o700)
    except OSError:
        pass
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    try:
        tmp.chmod(0o600)
    except OSError:
        pass
    tmp.replace(path)


def read_jsonl(path: Path) -> list[dict]:
    if not path.exists():
        return []
    out: list[dict] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.strip():
            try:
                out.append(json.loads(line))
            except ValueError:
                continue
    return out


def parse_num(val) -> float | None:
    """Parse values like '787', '$9.09', '$10.99-$14.29', '3.15万', '1.2K', '< 5'."""
    s = str(val or "").replace(",", "").strip()
    for sym in ("$", "£", "€", "¥"):
        s = s.replace(sym, "")
    s = s.strip()
    if not s:
        return None
    if s.startswith("<"):
        return 0.0
    m = re.match(r"^(\d+(?:\.\d+)?)\s*([万KkMm]?)", s)
    if not m:
        return None
    x = float(m.group(1))
    mult = {"万": 1e4, "K": 1e3, "k": 1e3, "M": 1e6, "m": 1e6}.get(m.group(2), 1.0)
    return x * mult


def title_of(row: dict) -> str:
    return " ".join(str(row.get("title_en") or row.get("title") or "").split())


def key_of(row: dict) -> str:
    pid = str(row.get("product_id") or row.get("item_id") or row.get("asin") or "").strip()
    if pid:
        return pid
    t = title_of(row).lower()
    return f"t:{t}" if t else ""


def all_snapshot_days(snap_root: Path | None = None) -> list[Path]:
    root = snap_root or get_snap_root()
    if not root.exists():
        return []
    return sorted(
        p for p in root.iterdir() if p.is_dir() and re.fullmatch(r"\d{4}-\d{2}-\d{2}", p.name)
    )
