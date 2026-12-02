#!/usr/bin/env python3
"""Closed-loop Settlement: Evaluate whether Early Line and Merge Score predictions actually worked.

Usage:
    python3 -I scripts/settle.py early --asof YYYY-MM-DD --horizon 14
    python3 -I scripts/settle.py merge --asof YYYY-MM-DD --horizon 28
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import common as cm
import early_line as el
import taxonomy_forms as tf
from stats_lite import wilson


def form_daily_totals(home: Path) -> dict[str, dict[str, float]]:
    rules, excludes, _ = tf.load_forms(home)
    assign, overrides = tf.load_assign(home), tf.load_overrides(home)
    totals: dict[str, dict[str, float]] = {}
    for day, rows in el.load_days(home).items():
        tot: dict[str, float] = {}
        for r in rows:
            f = tf.resolve_form(cm.key_of(r), assign, overrides) or tf.classify(
                cm.title_of(r), rules, excludes
            )
            if f in (cm.EXCLUDED, cm.PENDING):
                continue
            tot[f] = tot.get(f, 0.0) + (cm.parse_num(r.get("sales")) or 0.0)
        totals[day] = tot
    return totals


def pick_report(home: Path, kind: str, until: str) -> tuple[str, dict] | None:
    d = home / kind
    files = sorted(p for p in d.glob("*.json") if p.stem <= until) if d.exists() else []
    for p in reversed(files):
        doc = json.loads(p.read_text(encoding="utf-8"))
        if kind != "early" or doc.get("status") == "ok":
            return p.stem, doc
    return None


def rate_box(hits: list[bool]) -> dict:
    k, n = sum(hits), len(hits)
    iv = wilson(k, n)
    return {
        "k": k,
        "n": n,
        "rate": round(k / n, 3) if n else None,
        "interval": None if iv is None else [round(iv[0], 3), round(iv[1], 3)],
    }


def compare_boxes(a: dict, b: dict) -> str:
    if not a["interval"] or not b["interval"]:
        return "样本不足"
    if a["interval"][0] > b["interval"][1]:
        return "显著有效（两组 95% 区间不重叠）"
    if a["interval"][1] < b["interval"][0]:
        return "显著反向（需排查方法卡或回退）"
    return "说不清（两组 95% 区间重叠，暂不调参）"


def next_day_on_or_after(day: str, horizon: int, days: list[str]) -> str | None:
    target = (dt.date.fromisoformat(day) + dt.timedelta(days=horizon)).isoformat()
    cands = [d for d in days if d >= target]
    return cands[0] if cands else None


def settle_early(home: Path, asof: str, horizon: int) -> dict:
    cutoff = (dt.date.fromisoformat(asof) - dt.timedelta(days=horizon)).isoformat()
    picked = pick_report(home, "early", cutoff)
    if not picked:
        return {"kind": "early", "asof": asof, "horizon": horizon, "status": "暂无到期早线表"}
    _, doc = picked
    day = doc["data_date"]
    totals = form_daily_totals(home)
    end = next_day_on_or_after(day, horizon, sorted(totals))
    if not end:
        return {"kind": "early", "asof": asof, "horizon": horizon, "status": f"{day} 后 {horizon} 天暂无榜单"}
    groups: dict[str, list[bool]] = {"新·在涨": [], "新·不涨": [], "老·在涨": [], "老·不涨": []}
    for r in doc["forms"]:
        if r.get("status") != "ok":
            continue
        up = totals[end].get(r["form"], 0.0) > totals[day].get(r["form"], 0.0)
        groups["新·在涨" if r["rising"] != "不涨" else "新·不涨"].append(up)
        groups["老·在涨" if r.get("old_rising") else "老·不涨"].append(up)
    g = {k: rate_box(v) for k, v in groups.items()}
    return {
        "schema": "select.settle.v1",
        "kind": "early",
        "asof": asof,
        "horizon": horizon,
        "status": "ok",
        "from": day,
        "to": end,
        "groups": g,
        "new_verdict": compare_boxes(g["新·在涨"], g["新·不涨"]),
        "old_verdict": compare_boxes(g["老·在涨"], g["老·不涨"]),
    }


def settle_merge(home: Path, asof: str, horizon: int) -> dict:
    cutoff = (dt.date.fromisoformat(asof) - dt.timedelta(days=horizon)).isoformat()
    picked = pick_report(home, "merge", cutoff)
    if not picked:
        return {"kind": "merge", "asof": asof, "horizon": horizon, "status": "暂无到期合并表"}
    day, doc = picked
    totals = form_daily_totals(home)
    avail = sorted(totals)
    start_day = next((d for d in reversed(avail) if d <= day), None)
    end = next_day_on_or_after(start_day or day, horizon, avail) if start_day else None
    if not start_day or not end:
        return {"kind": "merge", "asof": asof, "horizon": horizon, "status": "缺少首尾日榜，无法结账"}
    by_line = {}
    for line in ("jiu", "early", "deep"):
        hi, lo = [], []
        for p in doc.get("pool", []):
            lv = (p.get("levels") or {}).get(line)
            if lv not in (0, 2):
                continue
            up = totals[end].get(p["form"], 0.0) > totals[start_day].get(p["form"], 0.0)
            (hi if lv == 2 else lo).append(up)
        b_hi, b_lo = rate_box(hi), rate_box(lo)
        by_line[line] = {"lv2": b_hi, "lv0": b_lo, "verdict": compare_boxes(b_hi, b_lo)}
    return {
        "schema": "select.settle.v1",
        "kind": "merge",
        "asof": asof,
        "horizon": horizon,
        "status": "ok",
        "from": start_day,
        "to": end,
        "lines": by_line,
    }


def render_md(res: dict) -> str:
    lines = [f"# 选品结账报告（{res['kind']}，asof={res['asof']}，h={res['horizon']} 天）", ""]
    if res["status"] != "ok":
        lines.append(f"状态：{res['status']}。")
        return "\n".join(lines) + "\n"
    lines.append(f"检验区间：`{res['from']}` → `{res['to']}`。")
    lines.append("")
    if res["kind"] == "early":
        lines += ["| 组别 | 事后上涨 | 胜率 | Wilson 95% 区间 |", "|---|---:|---:|---|"]
        for k, v in res["groups"].items():
            lines.append(f"| {k} | {v['k']}/{v['n']} | {v['rate'] if v['rate'] is not None else '—'} | {v['interval']} |")
        lines += ["", f"- 新方法结论：{res['new_verdict']}", f"- 老办法对照：{res['old_verdict']}"]
    else:
        lines += ["| 维度 | 2 级胜率（区间） | 0 级胜率（区间） | 结账结论 |", "|---|---|---|---|"]
        for k, v in res["lines"].items():
            a, b = v["lv2"], v["lv0"]
            lines.append(
                f"| {k} | {a['k']}/{a['n']} ({a['interval']}) | {b['k']}/{b['n']} ({b['interval']}) | {v['verdict']} |"
            )
    return "\n".join(lines) + "\n"


def main() -> int:
    ap = argparse.ArgumentParser(description="选品闭环结账检验")
    ap.add_argument("kind", choices=("early", "merge"))
    ap.add_argument("--asof", default=dt.date.today().isoformat())
    ap.add_argument("--horizon", type=int, default=14)
    args = ap.parse_args()
    home = cm.get_home()
    res = settle_early(home, args.asof, args.horizon) if args.kind == "early" else settle_merge(home, args.asof, args.horizon)
    out_dir = home / "settle"
    tag = f"{args.asof}-{args.kind}-h{args.horizon}"
    cm.write_private(out_dir / f"{tag}.json", json.dumps(res, ensure_ascii=False, indent=2))
    cm.write_private(out_dir / f"{tag}.md", render_md(res))
    print(f"结账 {tag}：状态={res['status']}；写入 {out_dir}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
