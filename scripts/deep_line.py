#!/usr/bin/env python3
"""Lower Layer · Deep Line (Pain Points & Fixability, 30% weight): Analyze 1-3 star review tags.

Algorithm:
  - Aggregate tagged reviews per Form across all snapshots up to --date.
  - Bad reviews = 1..3 stars. For each non-'其他' complaint_code:
      Compute Wilson 95% interval of k / n against 0.60 threshold.
      '集中' requires Wilson lower bound > 0.60 AND k >= 3 AND >= 2 distinct shops.
  - Level:
      0 = concentrated flaw judged '改不了' (highest priority override)
      2 = concentrated flaw judged '能改' (actionable differentiation opportunity)
      1 = weighted rating >= 4.0 with no concentrated flaw & >= 10 reads ('都好'), or inconclusive / '说过头'

Usage:
    python3 -I scripts/deep_line.py [--date YYYY-MM-DD]
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import common as cm
import taxonomy_forms as tf
from stats_lite import judge_against, wilson

LINE = 0.60
MIN_K = 3
MIN_SHOPS = 2
GOOD_RATING = 4.0
MIN_READ = 10
OTHER = "其他"


def flaws_of(form_id: str, home: Path) -> dict[str, dict]:
    p = tf.tax_dir(home) / f"flaws-{form_id}.json"
    if not p.exists():
        return {}
    return {it["code"]: it for it in json.loads(p.read_text(encoding="utf-8")).get("items", [])}


def analyse(until: str, home: Path | None = None) -> dict:
    home = home or cm.get_home()
    rules, excludes, need_of = tf.load_forms(home)
    names = tf.load_form_names(home)
    assign, overrides = tf.load_assign(home), tf.load_overrides(home)
    days = [d for d in cm.all_snapshot_days(cm.get_snap_root(home)) if d.name <= until]

    board: dict[str, dict] = {}
    for d in days:
        for r in tf.board_rows(d):
            k = cm.key_of(r)
            t = cm.title_of(r)
            f = tf.resolve_form(k, assign, overrides) or tf.classify(t, rules, excludes)
            info = {
                "shop": str(r.get("shop_name") or ""),
                "rating": cm.parse_num(r.get("rating")),
                "reviews": cm.parse_num(r.get("review_count")) or 0.0,
                "form": f,
            }
            if k:
                board[k] = info
            if t:
                board[f"t:{t.lower()}"] = info

    tags = [t for d in days for t in cm.read_jsonl(d / "review-tags.jsonl")]

    def info_of(t: dict) -> dict:
        pid = str(t.get("product_id") or "")
        return board.get(pid) or board.get(f"t:{cm.title_of(t).lower()}") or {}

    by_form: dict[str, list[dict]] = {}
    for t in tags:
        inf = info_of(t)
        f = inf.get("form") or tf.classify(cm.title_of(t), rules, excludes)
        if f in (cm.EXCLUDED, cm.PENDING):
            continue
        by_form.setdefault(f, []).append(
            {
                **t,
                "_shop": inf.get("shop") or str(t.get("shop_name") or ""),
                "_pid": str(t.get("product_id") or cm.title_of(t)),
            }
        )

    all_forms = sorted(
        set(by_form)
        | {v.get("form") for v in board.values() if v.get("form") not in (None, cm.EXCLUDED, cm.PENDING)}
    )
    res_forms = []
    for f in all_forms:
        ts = by_form.get(f, [])
        row: dict = {
            "form": f,
            "name": names.get(f, f),
            "need": need_of.get(f),
            "read": len(ts),
            "products": len({t["_pid"] for t in ts}),
        }
        if not ts:
            row.update({"status": "缺", "level": None})
            res_forms.append(row)
            continue

        flaws = flaws_of(f, home)
        bad = [t for t in ts if (cm.parse_num(t.get("stars")) or 5) <= 3]
        n = len(bad)
        codes = Counter(
            str(t.get("complaint_code")) for t in bad if t.get("complaint_code") not in (None, "", OTHER)
        )
        judged = []
        for code, k in codes.most_common():
            hit = [t for t in bad if str(t.get("complaint_code")) == code]
            shops = len({t["_shop"] for t in hit if t["_shop"]})
            iv = wilson(k, n)
            verdict = judge_against(iv, LINE)
            concentrated = verdict == "过" and k >= MIN_K and shops >= MIN_SHOPS
            judged.append(
                {
                    "code": code,
                    "name": (flaws.get(code) or {}).get("name"),
                    "fix": (flaws.get(code) or {}).get("fix", "待判"),
                    "k": k,
                    "n": n,
                    "interval": None if iv is None else [round(iv[0], 3), round(iv[1], 3)],
                    "verdict": "集中" if concentrated else "不集中" if verdict == "不过" else "说不清",
                    "shops": shops,
                    "quotes": [str(t.get("complaint") or "")[:160] for t in hit[:3]],
                }
            )

        prods = {t["_pid"]: info_of(t) for t in ts}
        wsum = sum(p["reviews"] for p in prods.values() if p.get("rating"))
        rating = (
            sum(p["rating"] * p["reviews"] for p in prods.values() if p.get("rating")) / wsum
            if wsum
            else None
        )
        conc = [j for j in judged if j["verdict"] == "集中"]
        all_good = rating is not None and rating >= GOOD_RATING and not conc and len(ts) >= MIN_READ

        if any(j["fix"] == "改不了" for j in conc):
            level, kind = 0, "改不了"
        elif any(j["fix"] == "能改" for j in conc):
            level, kind = 2, "能改"
        elif all_good:
            level, kind = 1, "都好"
        elif conc and all(j["fix"] == "说过头" for j in conc):
            level, kind = 1, "说过头"
        else:
            level, kind = 1, "说不清" if not conc else "毛病待判"

        lower = max((j["interval"][0] for j in conc if j["interval"]), default=None)
        row.update(
            {
                "status": "ok",
                "bad": n,
                "other_complaints": sum(1 for t in bad if t.get("complaint_code") in (None, "", OTHER)),
                "rating": None if rating is None else round(rating, 2),
                "flaws": judged,
                "level": level,
                "kind": kind,
                "lower_for_tiebreak": lower,
                "who": Counter(str(t["who"]) for t in ts if t.get("who")).most_common(3),
                "why_buy": Counter(str(t["why_buy"]) for t in ts if t.get("why_buy")).most_common(3),
                "wish": Counter(str(t["wish"]) for t in ts if t.get("wish")).most_common(3),
            }
        )
        res_forms.append(row)

    return {
        "schema": "select.deep.v1",
        "date": until,
        "tags": len(tags),
        "params": {
            "line": LINE,
            "min_k": MIN_K,
            "min_shops": MIN_SHOPS,
            "good_rating": GOOD_RATING,
            "min_read": MIN_READ,
        },
        "forms": res_forms,
    }


def render_md(res: dict) -> str:
    lines = [
        f"# 深线差评痛点表 {res['date']}",
        "",
        f"累计打标评价 {res['tags']} 条。",
        "",
        "| 样子 | 级别 | 判定 | 已读条数 | 款数 | 差评数 | 加权星级 | 集中毛病 |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for r in sorted(res["forms"], key=lambda x: (x["level"] is None, -(x["level"] or 0), -x["read"])):
        if r["status"] != "ok":
            lines.append(f"| {r['form']} {r['name']} | 缺 | 未读评价 | 0 | 0 | — | — | — |")
            continue
        conc = "；".join(
            f"{j['name'] or j['code']}（{j['k']}/{j['n']}，{j['fix']}）"
            for j in r["flaws"]
            if j["verdict"] == "集中"
        ) or "—"
        lines.append(
            f"| {r['form']} {r['name']} | {r['level']} | {r['kind']} | {r['read']} | "
            f"{r['products']} | {r['bad']} | {r['rating'] or '—'} | {conc} |"
        )
    return "\n".join(lines) + "\n"


def main() -> int:
    ap = argparse.ArgumentParser(description="下层深线：差评集中度与可改进性定级")
    ap.add_argument("--date", default=dt.date.today().isoformat())
    args = ap.parse_args()
    home = cm.get_home()
    res = analyse(args.date, home)
    out_dir = home / "deep"
    cm.write_private(out_dir / f"{args.date}.json", json.dumps(res, ensure_ascii=False, indent=2))
    cm.write_private(out_dir / f"{args.date}.md", render_md(res))
    lv = [r["level"] for r in res["forms"]]
    print(
        f"深线 {args.date}：打标 {res['tags']} 条，{len(lv)} 种样子（2 级 {lv.count(2)}、1 级 {lv.count(1)}、0 级 {lv.count(0)}、缺 {lv.count(None)}）；写入 {out_dir}"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
