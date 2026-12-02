#!/usr/bin/env python3
"""Bridge step: Classify raw product listings into standardized Need -> Form taxonomy.

Usage:
    python3 -I scripts/taxonomy_forms.py init     Scan snapshots and write taxonomy/form-assign.json
    python3 -I scripts/taxonomy_forms.py missing  List unassigned or pending items for Agent/human review
    python3 -I scripts/taxonomy_forms.py check    Compare manual/Agent overrides against regex rules
    python3 -I scripts/taxonomy_forms.py stats    Summarize item counts per Need and Form
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import common as cm

DAILY_BOARD = "daily-rank.jsonl"


def tax_dir(home: Path | None = None) -> Path:
    return (home or cm.get_home()) / "taxonomy"


def load_forms(home: Path | None = None) -> tuple[list[dict], list[re.Pattern], dict[str, str]]:
    forms_path = tax_dir(home) / "forms.json"
    if not forms_path.exists():
        raise SystemExit(f"找不到样子词表：{forms_path}")
    data = json.loads(forms_path.read_text(encoding="utf-8"))
    compiled = []
    for f in data.get("forms", []):
        compiled.append(
            {
                **f,
                "_all": [re.compile(p, re.I) for p in f.get("all", [])],
                "_none": [re.compile(p, re.I) for p in f.get("none", [])],
            }
        )
    excludes = [re.compile(p, re.I) for p in data.get("exclude_patterns", [])]
    need_of = {f["id"]: f["need"] for f in data.get("forms", [])}
    return compiled, excludes, need_of


def load_form_names(home: Path | None = None) -> dict[str, str]:
    data = json.loads((tax_dir(home) / "forms.json").read_text(encoding="utf-8"))
    return {f["id"]: f["name_zh"] for f in data.get("forms", [])}


def load_need_names(home: Path | None = None) -> dict[str, str]:
    p = tax_dir(home) / "needs.json"
    if not p.exists():
        return {}
    data = json.loads(p.read_text(encoding="utf-8"))
    return {n["id"]: n["name_zh"] for n in data.get("needs", [])}


def classify(title: str, forms: list[dict], excludes: list[re.Pattern]) -> str:
    t = title.lower()
    if any(p.search(t) for p in excludes):
        return cm.EXCLUDED
    for f in forms:
        if f["_all"] and all(p.search(t) for p in f["_all"]) and not any(p.search(t) for p in f["_none"]):
            return f["id"]
    return cm.PENDING


def load_assign(home: Path | None = None) -> dict[str, dict]:
    p = tax_dir(home) / "form-assign.json"
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else {}


def load_overrides(home: Path | None = None) -> dict[str, str]:
    p = tax_dir(home) / "forms-add.jsonl"
    return {
        str(r["id"]): str(r["form"])
        for r in cm.read_jsonl(p)
        if r.get("id") and r.get("form")
    }


def resolve_form(key: str, assign: dict[str, dict], overrides: dict[str, str]) -> str | None:
    if key in overrides:
        return overrides[key]
    hit = assign.get(key)
    return hit["form"] if hit else None


def board_rows(day_dir: Path) -> list[dict]:
    return cm.read_jsonl(day_dir / DAILY_BOARD)


def cmd_init(_: argparse.Namespace) -> int:
    home = cm.get_home()
    forms, excludes, _ = load_forms(home)
    assign = load_assign(home)
    added = 0
    for day in cm.all_snapshot_days(cm.get_snap_root(home)):
        for r in board_rows(day):
            k = cm.key_of(r)
            if not k or k in assign:
                continue
            title = cm.title_of(r)
            assign[k] = {
                "form": classify(title, forms, excludes),
                "by": "rule",
                "title": title,
                "first_day": day.name,
            }
            added += 1
    out = tax_dir(home) / "form-assign.json"
    cm.write_private(out, json.dumps(assign, ensure_ascii=False, indent=2))
    total = len(assign)
    pend = sum(1 for v in assign.values() if v["form"] == cm.PENDING)
    excl = sum(1 for v in assign.values() if v["form"] == cm.EXCLUDED)
    pct = pend / max(1, total - excl)
    print(f"归类初始化：新增 {added}，共 {total} 款（排除 {excl}，待定 {pend} / {pct:.0%}）；写入 {out}")
    return 0


def cmd_missing(args: argparse.Namespace) -> int:
    home = cm.get_home()
    forms, excludes, _ = load_forms(home)
    assign, overrides = load_assign(home), load_overrides(home)
    days = cm.all_snapshot_days(cm.get_snap_root(home))
    if not days:
        print("暂无快照目录。")
        return 0
    target = cm.get_snap_root(home) / (args.date or days[-1].name)
    seen = set()
    count = 0
    for r in board_rows(target):
        k = cm.key_of(r)
        if not k or k in seen or resolve_form(k, assign, overrides) not in (None, cm.PENDING):
            continue
        seen.add(k)
        count += 1
        title = cm.title_of(r)
        print(f"{k}\t{title}\t{classify(title, forms, excludes)}")
    if count == 0:
        print(f"{target.name} 无待补归类款。")
    return 0


def cmd_check(_: argparse.Namespace) -> int:
    home = cm.get_home()
    forms, excludes, _ = load_forms(home)
    assign, overrides = load_assign(home), load_overrides(home)
    confirmed = {}
    for r in cm.read_jsonl(tax_dir(home) / "forms-add.jsonl"):
        if r.get("id"):
            confirmed[str(r["id"])] = r.get("by") == "reviewer"
    diffs = []
    for k, form_id in overrides.items():
        if confirmed.get(k):
            continue
        title = (assign.get(k) or {}).get("title") or (k[2:] if k.startswith("t:") else "")
        if not title:
            continue
        rule_id = classify(title, forms, excludes)
        if rule_id != form_id:
            diffs.append((k, form_id, rule_id, title))
    for k, form_id, rule_id, title in diffs:
        print(f"{k}\t覆写={form_id}\t规则={rule_id}\t{title[:80]}")
    print(f"人工/Agent 覆写 {len(overrides)} 款（已审定 {sum(confirmed.values())}），与规则不一致 {len(diffs)} 款")
    return 0


def cmd_stats(_: argparse.Namespace) -> int:
    home = cm.get_home()
    _, _, need_of = load_forms(home)
    f_names = load_form_names(home)
    n_names = load_need_names(home)
    assign, overrides = load_assign(home), load_overrides(home)
    counts: dict[str, int] = {}
    for k in set(assign) | set(overrides):
        f = resolve_form(k, assign, overrides) or cm.PENDING
        counts[f] = counts.get(f, 0) + 1
    for nid, nname in n_names.items():
        fs = {f: c for f, c in counts.items() if need_of.get(f) == nid}
        detail = "，".join(f"{f_names.get(f, f)} {c}" for f, c in sorted(fs.items(), key=lambda x: -x[1]))
        print(f"{nid} {nname}：{sum(fs.values())} 款｜{detail or '无'}")
    print(f"待定 {counts.get(cm.PENDING, 0)}，排除 {counts.get(cm.EXCLUDED, 0)}")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description="拆方向：需求与样子词表归类工具")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("init", help="扫描历史快照初始化归类").set_defaults(fn=cmd_init)
    m = sub.add_parser("missing", help="列出指定日期（默认最新）未归类/待定商品")
    m.add_argument("--date", default=None)
    m.set_defaults(fn=cmd_missing)
    sub.add_parser("check", help="复核人工/Agent 覆写与正则规则的差异").set_defaults(fn=cmd_check)
    sub.add_parser("stats", help="按需求与样子汇总商品数量").set_defaults(fn=cmd_stats)
    args = ap.parse_args()
    return args.fn(args)


if __name__ == "__main__":
    sys.exit(main())
