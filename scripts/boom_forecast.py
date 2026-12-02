#!/usr/bin/env python3
"""Independent Boom-Probability Forecast: Estimate 3-month breakout probability from category pool.

Definition:
  - Relative YoY = category YoY / median YoY across entire pool in that month.
  - Confirmed Boom = Relative YoY >= 2.0 for 3 consecutive months (start = month 1, confirm = month 3).
  - Tiers at latest month:
      高 = last 2 months Relative YoY >= 1.5
      中 = only latest 1 month Relative YoY >= 1.5
      低 = neither (or '爆过' if already confirmed boom)
  - Misses: confirmed booms that did NOT trigger 高/中 in the 3 months prior to start month.

Usage:
    python3 -I scripts/boom_forecast.py events [--date YYYY-MM-DD]
    python3 -I scripts/boom_forecast.py tiers  [--date YYYY-MM-DD]
    python3 -I scripts/boom_forecast.py misses [--date YYYY-MM-DD]
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import common as cm
from stats_lite import wilson

BOOM_RATIO = 2.0
BOOM_RUN = 3
SIGNAL_THR = 1.5
AHEAD = 3


def load_pool(home: Path) -> dict[str, dict]:
    p = home / "boom" / "pool.jsonl"
    if not p.exists():
        raise SystemExit(f"找不到爆卖回测池：{p}")
    return {r["id"]: r for r in cm.read_jsonl(p) if r.get("id")}


def all_months(pool: dict[str, dict]) -> list[str]:
    return sorted({m for r in pool.values() for m, _ in r.get("monthly", [])})


def pool_median_yoy(pool: dict[str, dict], months: list[str]) -> dict[str, float]:
    med: dict[str, float] = {}
    maps = [{m: float(v) for m, v in r.get("monthly", []) if v} for r in pool.values()]
    for m in months:
        prev = f"{int(m[:4]) - 1}{m[4:]}"
        rs = sorted(d[m] / d[prev] for d in maps if d.get(m) and d.get(prev))
        if rs:
            mid = len(rs) // 2
            med[m] = rs[mid] if len(rs) % 2 else (rs[mid - 1] + rs[mid]) / 2.0
    return med


def rel_yoy(rec: dict, med: dict[str, float]) -> dict[str, float | None]:
    d = {m: float(v) for m, v in rec.get("monthly", []) if v}
    out: dict[str, float | None] = {}
    for m in sorted(med):
        prev = f"{int(m[:4]) - 1}{m[4:]}"
        out[m] = (d[m] / d[prev] / med[m]) if d.get(m) and d.get(prev) and med[m] else None
    return out


def find_boom(ry: dict[str, float | None]) -> tuple[str | None, str | None, bool]:
    """Return (start_month, confirm_month, unclear_start)."""
    ms = sorted(ry)
    run, start = 0, None
    for idx, m in enumerate(ms):
        v = ry[m]
        if v is not None and v >= BOOM_RATIO:
            if run == 0:
                start = m
            run += 1
            if run >= BOOM_RUN:
                unclear = start == ms[0]
                return start, m, unclear
        else:
            run, start = 0, None
    return None, None, False


def compute_core(pool: dict[str, dict]) -> dict:
    months = all_months(pool)
    med = pool_median_yoy(pool, months)
    yoy_months = sorted(med)
    ry_map = {cid: rel_yoy(rec, med) for cid, rec in pool.items()}
    events = {}
    for cid, ry in ry_map.items():
        st, cf, unc = find_boom(ry)
        if st:
            events[cid] = {"id": cid, "zh": pool[cid].get("zh", cid), "start": st, "confirm": cf, "unclear_start": unc}
    return {"months": yoy_months, "med": med, "ry": ry_map, "events": events}


def _rate_obj(k: int, n: int) -> dict:
    iv = wilson(k, n)
    return {
        "k": k,
        "n": n,
        "rate": round(k / n, 4) if n else None,
        "interval": None if iv is None else [round(iv[0], 4), round(iv[1], 4)],
    }


def _tier_at(ry: dict[str, float | None], ms: list[str], idx: int) -> str:
    cur = ry.get(ms[idx])
    prev = ry.get(ms[idx - 1]) if idx > 0 else None
    if cur is not None and cur >= SIGNAL_THR and prev is not None and prev >= SIGNAL_THR:
        return "高"
    if cur is not None and cur >= SIGNAL_THR:
        return "中"
    return "低"


def cmd_events(args: argparse.Namespace) -> int:
    home = cm.get_home()
    pool = load_pool(home)
    core = compute_core(pool)
    ms = core["months"]
    total_obs, total_hits = 0, 0
    for cid, ry in core["ry"].items():
        ev = core["events"].get(cid)
        if ev and ev["unclear_start"]:
            continue
        cf_idx = ms.index(ev["confirm"]) if ev else None
        for idx in range(len(ms) - AHEAD):
            if ry.get(ms[idx]) is None:
                continue
            if cf_idx is not None and idx >= cf_idx:
                continue
            total_obs += 1
            if cf_idx is not None and idx < cf_idx <= idx + AHEAD:
                total_hits += 1
    base = _rate_obj(total_hits, total_obs)
    today = args.date or dt.date.today().isoformat()
    res = {
        "schema": "select.boom.events.v1",
        "date": today,
        "pool_size": len(pool),
        "base_rate": base,
        "events": list(core["events"].values()),
    }
    out_dir = home / "boom"
    cm.write_private(out_dir / f"{today}-events.json", json.dumps(res, ensure_ascii=False, indent=2))
    md = [
        f"# 爆卖回测事件表 {today}",
        "",
        f"类目池规模：{len(pool)} 个。全体基础概率：{base['k']}/{base['n']} = "
        f"{(base['rate'] or 0):.2%}（95% 区间 {base['interval']}）。",
        "",
        "| 类目 | 起爆月 | 确认月 | 起点明确 |",
        "|---|---|---|---|",
    ]
    for ev in res["events"]:
        md.append(f"| {ev['id']} {ev['zh']} | {ev['start']} | {ev['confirm']} | {'否' if ev['unclear_start'] else '是'} |")
    cm.write_private(out_dir / f"{today}-events.md", "\n".join(md) + "\n")
    print(f"爆卖事件 {today}：池 {len(pool)} 类，确认爆 {len(res['events'])} 个，基础概率 {(base['rate'] or 0):.2%}")
    return 0


def cmd_tiers(args: argparse.Namespace) -> int:
    home = cm.get_home()
    pool = load_pool(home)
    core = compute_core(pool)
    ms = core["months"]
    if not ms:
        raise SystemExit("回测池没有足够的同比月份（需 >= 13 个月）")

    stats = {t: [0, 0] for t in ("高", "中", "低", "全体")}
    for cid, ry in core["ry"].items():
        ev = core["events"].get(cid)
        if ev and ev["unclear_start"]:
            continue
        cf_idx = ms.index(ev["confirm"]) if ev else None
        for idx in range(len(ms) - AHEAD):
            if ry.get(ms[idx]) is None:
                continue
            if cf_idx is not None and idx >= cf_idx:
                continue
            tier = _tier_at(ry, ms, idx)
            hit = 1 if (cf_idx is not None and idx < cf_idx <= idx + AHEAD) else 0
            stats[tier][0] += hit
            stats[tier][1] += 1
            stats["全体"][0] += hit
            stats["全体"][1] += 1

    tier_rates = {t: _rate_obj(k, n) for t, (k, n) in stats.items()}
    latest_idx = len(ms) - 1
    latest_m = ms[latest_idx]
    items = []
    for cid, rec in sorted(pool.items()):
        ev = core["events"].get(cid)
        if ev:
            tier = "爆过"
            prob = None
        else:
            tier = _tier_at(core["ry"][cid], ms, latest_idx)
            prob = tier_rates[tier]
        items.append(
            {
                "id": cid,
                "zh": rec.get("zh", cid),
                "tier": tier,
                "latest_rel_yoy": None
                if core["ry"][cid].get(latest_m) is None
                else round(core["ry"][cid][latest_m], 3),
                "prob": prob,
            }
        )

    today = args.date or dt.date.today().isoformat()
    res = {
        "schema": "select.boom.tiers.v1",
        "date": today,
        "latest_month": latest_m,
        "pool_size": len(pool),
        "tier_rates": tier_rates,
        "items": items,
    }
    out_dir = home / "boom"
    cm.write_private(out_dir / "tiers.json", json.dumps(res, ensure_ascii=False, indent=2))
    md = [
        f"# 爆卖概率三档预测（截止 {latest_m}）",
        "",
        "| 档位 | 历史命中 | 概率 | Wilson 95% 区间 |",
        "|---|---:|---:|---|",
    ]
    for t in ("高", "中", "低", "全体"):
        r = tier_rates[t]
        md.append(f"| {t} | {r['k']}/{r['n']} | {(r['rate'] or 0):.2%} | {r['interval']} |")
    md += ["", "## 最新月各品类档位", "", "| 类目 | 档位 | 最新相对同比 | 3 月内爆卖参考概率 |", "|---|---|---:|---:|"]
    order = {"高": 0, "中": 1, "低": 2, "爆过": 3}
    for it in sorted(items, key=lambda x: (order[x["tier"]], -(x["latest_rel_yoy"] or -1))):
        p_txt = "—" if not it["prob"] or it["prob"]["rate"] is None else f"{it['prob']['rate']:.1%}"
        ry_txt = "—" if it["latest_rel_yoy"] is None else f"{it['latest_rel_yoy']:.2f}x"
        md.append(f"| {it['id']} {it['zh']} | {it['tier']} | {ry_txt} | {p_txt} |")
    cm.write_private(out_dir / f"{today}-tiers.md", "\n".join(md) + "\n")
    hi = sum(1 for x in items if x["tier"] == "高")
    mid = sum(1 for x in items if x["tier"] == "中")
    print(f"爆卖三档 {today}：高 {hi}、中 {mid}、爆过 {sum(1 for x in items if x['tier'] == '爆过')}；写入 {out_dir}")
    return 0


def cmd_misses(args: argparse.Namespace) -> int:
    home = cm.get_home()
    pool = load_pool(home)
    core = compute_core(pool)
    ms = core["months"]
    misses = []
    for cid, ev in core["events"].items():
        if ev["unclear_start"]:
            continue
        st_idx = ms.index(ev["start"])
        prior_idxs = [i for i in range(max(0, st_idx - 3), st_idx)]
        triggered = any(_tier_at(core["ry"][cid], ms, i) in ("高", "中") for i in prior_idxs)
        if not triggered:
            hist = {ms[i]: round(core["ry"][cid][ms[i]], 2) for i in range(max(0, st_idx - 6), st_idx) if core["ry"][cid].get(ms[i]) is not None}
            misses.append({**ev, "prior_6m_rel_yoy": hist})

    today = args.date or dt.date.today().isoformat()
    out_dir = home / "boom"
    res = {"schema": "select.boom.misses.v1", "date": today, "misses": misses}
    cm.write_private(out_dir / f"{today}-misses.json", json.dumps(res, ensure_ascii=False, indent=2))
    md = [f"# 爆卖漏判清单 {today}", "", f"起爆前 3 个月未触发高/中先兆的品类：{len(misses)} 个。", ""]
    for m in misses:
        md.append(f"- `{m['id']}` {m['zh']}（起爆 {m['start']}，确认 {m['confirm']}）：前 6 月相对同比 `{m['prior_6m_rel_yoy']}`")
    cm.write_private(out_dir / f"{today}-misses.md", "\n".join(md) + "\n")
    print(f"爆卖漏判 {today}：{len(misses)} 个；写入 {out_dir}")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description="独立爆卖概率回测与三档预测")
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name, fn in (("events", cmd_events), ("tiers", cmd_tiers), ("misses", cmd_misses)):
        p = sub.add_parser(name)
        p.add_argument("--date", default=None)
        p.set_defaults(fn=fn)
    args = ap.parse_args()
    return args.fn(args)


if __name__ == "__main__":
    sys.exit(main())
