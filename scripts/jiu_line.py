#!/usr/bin/env python3
"""Lower Layer · Jiu Line (Durability, 40% weight): Classify each Need's monthly sales curve.

Rules:
  1. < 24 months -> 太新看不出 (level 1)
  2. Top-3 months > 50% of 24m total AND last-3m avg < 30% of peak -> 一阵风 (level 0)
  3. STL deseasonalized Mann-Kendall down (p < 0.10) AND 12m YoY < -20% -> 衰退 (level 0)
  4. Seasonal peak-to-trough drop > 40% -> 季节性 (level 1)
  5. Otherwise with >= 1 active SKU listed >= 12 months ago -> 常青 (level 2); else 太新看不出 (level 1)
  6. Multi-source inputs take the stricter (minimum) level; manual reason '一时的' lowers level by 1.

Usage:
    python3 -I scripts/jiu_line.py [--date YYYY-MM-DD]
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import common as cm
import taxonomy_forms as tf
from stats_lite import mann_kendall, theil_sen

MIN_MONTHS = 24
FAD_TOP3 = 0.50
FAD_FALL = 0.30
MK_P = 0.10
DECLINE = 0.20
SEASON_DROP = 0.40
OLD_MONTHS = 12
LEVEL = {"常青": 2, "季节性": 1, "太新看不出": 1, "衰退": 0, "一阵风": 0}


def months_between(a: str, b: str) -> int:
    ya, ma = int(a[:4]), int(a[5:7])
    yb, mb = int(b[:4]), int(b[5:7])
    return (yb - ya) * 12 + (mb - ma)


def classify_need(doc: dict) -> dict:
    ms = sorted(
        (m for m in doc.get("monthly", []) if m.get("sales") is not None),
        key=lambda m: m["month"],
    )
    ys = [float(m["sales"]) for m in ms]
    out = {
        "source": doc.get("source", "unknown"),
        "months": len(ys),
        "first": ms[0]["month"] if ms else None,
        "last": ms[-1]["month"] if ms else None,
    }
    if len(ys) < MIN_MONTHS:
        return {**out, "class": "太新看不出", "why": f"仅 {len(ys)} 个月，不满 {MIN_MONTHS}"}

    y24 = ys[-24:]
    total_24 = sum(y24)
    top3 = sum(sorted(y24, reverse=True)[:3]) / total_24 if total_24 else 0.0
    peak = max(y24)
    last3 = sum(y24[-3:]) / 3.0
    out.update(
        {
            "top3_share": round(top3, 3),
            "last3_vs_peak": round(last3 / peak, 3) if peak else None,
        }
    )
    if top3 > FAD_TOP3 and peak and last3 < FAD_FALL * peak:
        return {
            **out,
            "class": "一阵风",
            "why": f"最高 3 月占 {top3:.0%}，近 3 月均值跌至峰值 {last3 / peak:.0%}",
        }

    recent, prior = sum(ys[-12:]), sum(ys[-24:-12])
    change = (recent / prior - 1.0) if prior else None

    try:
        from statsmodels.tsa.seasonal import STL

        res = STL(ys, period=12, robust=True).fit()
        deseason = [float(t) + float(r) for t, r in zip(res.trend, res.resid, strict=True)]
        season = [float(x) for x in res.seasonal[-12:]]
        level = sum(float(x) for x in res.trend[-12:]) / 12.0
        high, low = level + max(season), level + min(season)
        drop = (high - low) / high if high > 0 else None
    except ImportError:
        deseason = ys
        high, low = max(ys[-12:]), min(ys[-12:])
        drop = (high - low) / high if high > 0 else None
        out["stl_note"] = "未装 statsmodels，使用原始序列近似"

    mk = mann_kendall(deseason[-24:])
    slope = theil_sen(deseason[-24:])
    out.update(
        {
            "mk_p": round(mk["p"], 4) if mk["p"] is not None else None,
            "mk_trend": mk["trend"],
            "slope_per_month": None if slope is None else round(slope, 2),
            "yoy_12m": None if change is None else round(change, 3),
            "season_drop": None if drop is None else round(drop, 3),
        }
    )

    if mk["trend"] == "down" and mk["p"] is not None and mk["p"] < MK_P and change is not None and change < -DECLINE:
        return {
            **out,
            "class": "衰退",
            "why": f"去季节后向下（p={mk['p']:.3f}），近 12 月同比 {change:+.0%}",
        }

    if drop is not None and drop > SEASON_DROP:
        return {**out, "class": "季节性", "why": f"淡季较旺季回落 {drop:.0%}"}

    last_ym = ms[-1]["month"]
    old = [
        p
        for p in doc.get("old_products", [])
        if p.get("listed")
        and months_between(str(p["listed"])[:7], last_ym) >= OLD_MONTHS
        and (p.get("last_month_sales") or 0) > 0
    ]
    out["old_products_12m"] = len(old)
    if old:
        return {
            **out,
            "class": "常青",
            "why": f"无衰退、低季节波动，且有 {len(old)} 款上架满 12 个月仍在售",
        }
    return {**out, "class": "太新看不出", "why": "曲线平稳但缺少上架满 12 个月的在售老款"}


def main() -> int:
    ap = argparse.ArgumentParser(description="下层久线：需求长期稳定性归类定级")
    ap.add_argument("--date", default=dt.date.today().isoformat())
    args = ap.parse_args()

    home = cm.get_home()
    root = home / "jiu"
    in_dir = root / "input"
    inputs = sorted(in_dir.glob("*.json")) if in_dir.exists() else []
    reasons_p = root / "reasons.json"
    reasons = json.loads(reasons_p.read_text(encoding="utf-8")) if reasons_p.exists() else {}
    needs = tf.load_need_names(home)

    per_need: dict[str, list[dict]] = {}
    for p in inputs:
        doc = json.loads(p.read_text(encoding="utf-8"))
        nid = str(doc.get("need"))
        per_need.setdefault(nid, []).append(classify_need(doc))
    for nid in per_need:
        needs.setdefault(nid, nid)

    rows = []
    for nid, name in needs.items():
        got = per_need.get(nid, [])
        if not got:
            rows.append({"need": nid, "name": name, "class": "缺", "level": None, "sources": []})
            continue
        enough = [g for g in got if g["months"] >= MIN_MONTHS]
        used = enough or got
        lv = min(LEVEL[g["class"]] for g in used)
        classes = sorted({g["class"] for g in used})
        cls = (
            classes[0]
            if len(classes) == 1
            else "多源不一致：" + "／".join(f"{g['source']}={g['class']}" for g in used)
        )
        if reasons.get(nid) == "一时的" and lv > 0:
            lv -= 1
            cls += "（缘由一时的，降 1 级）"
        rows.append(
            {
                "need": nid,
                "name": name,
                "class": cls,
                "level": lv,
                "reason": reasons.get(nid),
                "sources": used,
            }
        )

    res = {"schema": "select.jiu.v1", "date": args.date, "needs": rows}
    cm.write_private(root / f"{args.date}.json", json.dumps(res, ensure_ascii=False, indent=2))
    md = [
        f"# 久线需求分级表 {args.date}",
        "",
        "| 需求 | 归类 | 级别 | 统计依据 |",
        "|---|---|---|---|",
    ]
    for r in rows:
        why = "；".join(s.get("why", "") for s in r["sources"]) or "尚未入数"
        md.append(f"| {r['need']} {r['name']} | {r['class']} | {r['level'] if r['level'] is not None else '缺'} | {why} |")
    cm.write_private(root / f"{args.date}.md", "\n".join(md) + "\n")
    done = [r for r in rows if r["level"] is not None]
    print(f"久线 {args.date}：需求 {len(rows)} 个，有数 {len(done)}（2 级 {sum(1 for r in done if r['level'] == 2)}）；写入 {root}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
