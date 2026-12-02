#!/usr/bin/env python3
"""Lower Layer · Early Line (Momentum & Crowding, 30% weight): Spot emerging Forms from daily ranks.

Algorithm:
  - Unit = Form (aggregate daily sales across ranked listings of that Form).
  - Price-drop filter: drop listings whose price falls >= 20% below their prior 7-day median.
  - Rising (all 3 required):
      1) 7-day log1p Theil-Sen slope -> daily growth >= 5%
      2) 7-day Mann-Kendall trend up with p < 0.10
      3) >= 5 of recent 7 days strictly above prior 7-day median
  - Crowding: top-3 shops > 60% of 7-day sales OR >= 5 newly entering shops in 14 days.
  - Freshness ('新'): >= 2 newly ranked listings in last 7 days with reviews <= 50 from >= 2 shops.
  - Level: 2 = (rising or new) and not crowded; 1 = (rising or new) and crowded; 0 = neither.

Usage:
    python3 -I scripts/early_line.py [--date YYYY-MM-DD]
"""
from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path
from statistics import median

sys.path.insert(0, str(Path(__file__).resolve().parent))
import common as cm
import taxonomy_forms as tf
from stats_lite import mann_kendall, theil_sen

MIN_DAYS = 7
SLOPE_MIN = 0.05
MK_P = 0.10
CONFIRM = (5, 7)
TOP3_SHARE = 0.60
NEW_SHOPS = 5
NEW_REVIEWS_MAX = 50
NEW_MIN_ITEMS, NEW_MIN_SHOPS = 2, 2
PRICE_DROP = 0.20


def load_days(home: Path | None = None) -> dict[str, list[dict]]:
    by_day: dict[str, tuple[str, list[dict]]] = {}
    for d in cm.all_snapshot_days(cm.get_snap_root(home)):
        rows = tf.board_rows(d)
        if not rows:
            continue
        pdate = str(rows[0].get("period_date") or d.name)
        stamp = max(str(r.get("fetched_at") or "") for r in rows)
        if pdate not in by_day or stamp > by_day[pdate][0]:
            by_day[pdate] = (stamp, rows)
    return {k: v[1] for k, v in sorted(by_day.items())}


def analyse(target: str | None, home: Path | None = None) -> dict:
    home = home or cm.get_home()
    rules, excludes, need_of = tf.load_forms(home)
    names = tf.load_form_names(home)
    assign, overrides = tf.load_assign(home), tf.load_overrides(home)
    days_all = load_days(home)
    days = [d for d in days_all if target is None or d <= target]
    if not days:
        return {"schema": "select.early.v1", "data_date": target, "status": "没有数据", "forms": []}
    last = days[-1]

    def form_of(r: dict) -> str:
        return tf.resolve_form(cm.key_of(r), assign, overrides) or tf.classify(
            cm.title_of(r), rules, excludes
        )

    sales: dict[str, dict[str, float]] = {}
    price: dict[str, dict[str, float]] = {}
    meta: dict[str, dict] = {}
    first_seen: dict[str, str] = {}
    for d in days:
        for r in days_all[d]:
            k = cm.key_of(r)
            f = form_of(r)
            if not k or f in (cm.EXCLUDED, cm.PENDING):
                continue
            sales.setdefault(k, {})[d] = sales.get(k, {}).get(d, 0.0) + (cm.parse_num(r.get("sales")) or 0.0)
            pr = cm.parse_num(r.get("price"))
            if pr is not None:
                price.setdefault(k, {})[d] = pr
            meta[k] = {
                "form": f,
                "shop": str(r.get("shop_name") or ""),
                "reviews": cm.parse_num(r.get("review_count")) or 0.0,
                "title": cm.title_of(r),
            }
            first_seen.setdefault(k, d)

    dropped: dict[str, str] = {}
    for k, ps in price.items():
        seq = [d for d in days if d in ps]
        for i, d in enumerate(seq):
            prev = [ps[x] for x in seq[max(0, i - 7) : i]]
            if len(prev) >= 3 and ps[d] <= (1.0 - PRICE_DROP) * median(prev):
                dropped.setdefault(k, d)

    by_form: dict[str, list[str]] = {}
    for k, m in meta.items():
        by_form.setdefault(m["form"], []).append(k)

    enough = len(days) >= MIN_DAYS
    recent, before = days[-7:], days[-14:-7]
    base_days = set(days[:3])
    out_forms = []
    for f, keys in sorted(by_form.items()):
        row: dict = {
            "form": f,
            "name": names.get(f, f),
            "need": need_of.get(f),
            "items": len(keys),
            "days": len(days),
        }
        if not enough:
            row.update({"status": "数不够", "level": None})
            out_forms.append(row)
            continue

        kept = [k for k in keys if k not in dropped]
        total = {d: sum(sales[k].get(d, 0.0) for k in kept) for d in days}
        ys = [math.log1p(total[d]) for d in recent]
        slope = theil_sen(ys)
        daily = math.expm1(slope) if slope is not None else None
        mk = mann_kendall(ys)
        if len(before) >= 3:
            base = median(total[d] for d in before)
            hits = sum(1 for d in recent if total[d] > base)
            confirm = "过" if hits >= CONFIRM[0] else "不过"
        else:
            hits, confirm = None, "缺"

        s1 = daily is not None and daily >= SLOPE_MIN
        s2 = mk["trend"] == "up" and mk["p"] is not None and mk["p"] < MK_P
        rising = (
            "在涨"
            if (s1 and s2 and confirm == "过")
            else "在涨（待确认）"
            if (s1 and s2 and confirm == "缺")
            else "不涨"
        )

        shop_sales: dict[str, float] = {}
        for k in kept:
            shop_sales[meta[k]["shop"]] = shop_sales.get(meta[k]["shop"], 0.0) + sum(
                sales[k].get(d, 0.0) for d in recent
            )
        tot7 = sum(shop_sales.values())
        top3 = sum(sorted(shop_sales.values(), reverse=True)[:3]) / tot7 if tot7 else None

        shop_first: dict[str, str] = {}
        for k in keys:
            sh = meta[k]["shop"]
            shop_first[sh] = min(shop_first.get(sh, first_seen[k]), first_seen[k])
        new_shops = sum(1 for d0 in shop_first.values() if d0 not in base_days and d0 in days[-14:])

        crowd = []
        if top3 is not None and top3 > TOP3_SHARE:
            crowd.append("被头部占着")
        if new_shops >= NEW_SHOPS:
            crowd.append("正在挤")

        new_items = [
            k
            for k in keys
            if first_seen[k] in recent and first_seen[k] not in base_days and meta[k]["reviews"] <= NEW_REVIEWS_MAX
        ]
        new_ok = len(new_items) >= NEW_MIN_ITEMS and len({meta[k]["shop"] for k in new_items}) >= NEW_MIN_SHOPS
        rise_ok = rising != "不涨"
        level = (2 if not crowd else 1) if (new_ok or rise_ok) else 0

        a = sum(total[d] for d in days[-3:]) / 3.0
        b = sum(total[d] for d in days[-7:-3]) / 4.0
        old_ratio = (a / b) if b else None

        row.update(
            {
                "status": "ok",
                "total_last": round(total[last], 1),
                "daily_growth": None if daily is None else round(daily, 4),
                "mk_p": None if mk["p"] is None else round(mk["p"], 4),
                "confirm": confirm,
                "confirm_hits": hits,
                "rising": rising,
                "top3_share": None if top3 is None else round(top3, 3),
                "new_shops": new_shops,
                "crowd": crowd,
                "new_items": len(new_items),
                "new_ok": new_ok,
                "price_drop_items": sum(1 for k in keys if k in dropped),
                "level": level,
                "old_ratio": None if old_ratio is None else round(old_ratio, 3),
                "old_rising": bool(old_ratio and old_ratio >= 1.2),
                "slope_for_tiebreak": None if slope is None else round(slope, 5),
            }
        )
        out_forms.append(row)

    return {
        "schema": "select.early.v1",
        "data_date": last,
        "days": len(days),
        "first_day": days[0],
        "status": "ok" if enough else "数不够",
        "params": {
            "slope_min": SLOPE_MIN,
            "mk_p": MK_P,
            "confirm": CONFIRM,
            "top3_share": TOP3_SHARE,
            "new_shops": NEW_SHOPS,
            "price_drop": PRICE_DROP,
        },
        "forms": out_forms,
    }


def render_md(res: dict) -> str:
    lines = [
        f"# 早线冒头表 {res.get('data_date')}",
        "",
        f"数据日 {res.get('first_day')}～{res.get('data_date')}，共 {res.get('days', 0)} 天。状态：{res['status']}。",
        "",
    ]
    if res["status"] != "ok":
        lines += [f"数据日不足 {MIN_DAYS} 天，暂不判定涨势。", "", "| 样子 | 款数 |", "|---|---|"]
        lines += [f"| {r['form']} {r['name']} | {r['items']} |" for r in res["forms"]]
        return "\n".join(lines) + "\n"

    lines += [
        "| 样子 | 级别 | 涨不涨 | 日均增速 | p | 连续确认 | 刚露头新品 | 剔除降价款 | Top3 店份额 | 新进店 | 拥挤度 | 老办法比值 |",
        "|---|---|---|---|---|---|---|---|---|---|---|---|",
    ]
    for r in sorted(res["forms"], key=lambda x: (-(x.get("level") or 0), -(x.get("slope_for_tiebreak") or -9))):
        g = "—" if r.get("daily_growth") is None else f"{r['daily_growth']:.1%}"
        sh = "—" if r.get("top3_share") is None else f"{r['top3_share']:.0%}"
        lines.append(
            f"| {r['form']} {r['name']} | {r['level']} | {r['rising']} | {g} | {r['mk_p']} | "
            f"{r['confirm']} | {r['new_items']} | {r['price_drop_items']} | {sh} | {r['new_shops']} | "
            f"{'、'.join(r['crowd']) or '不挤'} | {r['old_ratio']} |"
        )
    return "\n".join(lines) + "\n"


def main() -> int:
    ap = argparse.ArgumentParser(description="下层早线：日榜冒头与拥挤度检测")
    ap.add_argument("--date", default=None, help="截止数据日 YYYY-MM-DD（默认最新）")
    args = ap.parse_args()
    home = cm.get_home()
    res = analyse(args.date, home)
    out_dir = home / "early"
    tag = res.get("data_date") or "empty"
    cm.write_private(out_dir / f"{tag}.json", json.dumps(res, ensure_ascii=False, indent=2))
    cm.write_private(out_dir / f"{tag}.md", render_md(res))
    lv = [r.get("level") for r in res["forms"]]
    print(f"早线 {tag}：{len(lv)} 种样子（2 级 {lv.count(2)}、1 级 {lv.count(1)}、0 级 {lv.count(0)}）；写入 {out_dir}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
