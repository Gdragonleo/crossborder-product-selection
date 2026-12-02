#!/usr/bin/env python3
"""Merge Layer: Combine Jiu (40%), Early (30%), Deep (30%) scores with hard compliance gates.

Formula:
    total = jiu_level * 20 + early_level * 15 + deep_level * 15  (max 100)
Hard gates (separate from score; any '不过' blocks candidate from confirmation desk):
    ip, banned, cert, price_ratio

Usage:
    python3 -I scripts/merge_score.py [--date YYYY-MM-DD] [--top 10]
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

WEIGHTS = {"jiu": 20, "early": 15, "deep": 15}
LABELS = {"jiu": "久", "early": "早", "deep": "深"}
PER_NEED = 3
SKIP_DAYS = 30
GATES = ("ip", "banned", "cert", "price_ratio")
GATE_NAMES = {"ip": "IP", "banned": "禁售", "cert": "认证", "price_ratio": "售价3倍"}


def latest_report(home: Path, kind: str, until: str) -> dict | None:
    d = home / kind
    files = sorted(p for p in d.glob("*.json") if p.stem <= until) if d.exists() else []
    return json.loads(files[-1].read_text(encoding="utf-8")) if files else None


def main() -> int:
    ap = argparse.ArgumentParser(description="三线合并打分与 Top N 确认台生成")
    ap.add_argument("--date", default=dt.date.today().isoformat())
    ap.add_argument("--top", type=int, default=10)
    args = ap.parse_args()

    home = cm.get_home()
    _, _, need_of = tf.load_forms(home)
    form_names = tf.load_form_names(home)
    need_names = tf.load_need_names(home)

    early = latest_report(home, "early", args.date)
    deep = latest_report(home, "deep", args.date)
    jiu = latest_report(home, "jiu", args.date)

    e_by = {r["form"]: r for r in (early or {}).get("forms", [])}
    d_by = {r["form"]: r for r in (deep or {}).get("forms", [])}
    j_by = {r["need"]: r for r in (jiu or {}).get("needs", [])}

    gates_p = tf.tax_dir(home) / "gates.json"
    gates = json.loads(gates_p.read_text(encoding="utf-8")) if gates_p.exists() else {}
    decisions = cm.read_jsonl(home / "confirm" / "decisions.jsonl")
    today = dt.date.fromisoformat(args.date)

    pool = []
    candidates = sorted(set(e_by) | {k for k, v in d_by.items() if v.get("read")})
    for f in candidates:
        if f not in form_names:
            continue
        nid = need_of[f]
        j, e, d = j_by.get(nid) or {}, e_by.get(f) or {}, d_by.get(f) or {}
        lv = {"jiu": j.get("level"), "early": e.get("level"), "deep": d.get("level")}
        missing = [k for k, v in lv.items() if v is None]
        total = sum((v or 0) * WEIGHTS[k] for k, v in lv.items())
        g = gates.get(f, {})
        gate = {k: g.get(k, "待核") for k in GATES}
        gate_why = {k: v for k, v in (g.get("why") or {}).items() if k in GATES and v}
        red = [f"久线：{j.get('class')}"] if any(x in str(j.get("class") or "") for x in ("一阵风", "衰退")) else []
        pool.append(
            {
                "form": f,
                "name": form_names[f],
                "need": nid,
                "need_name": need_names.get(nid, nid),
                "levels": lv,
                "missing": missing,
                "total": total,
                "gates": gate,
                "gate_why": gate_why,
                "blocked": [GATE_NAMES[k] for k, v in gate.items() if v == "不过"],
                "red": red,
                "early_rising": e.get("rising"),
                "deep_kind": d.get("kind"),
                "jiu_class": j.get("class"),
                "_t1": e.get("slope_for_tiebreak") if e.get("slope_for_tiebreak") is not None else -9.0,
                "_t2": d.get("lower_for_tiebreak") if d.get("lower_for_tiebreak") is not None else -1.0,
            }
        )

    chosen, skipped = set(), set()
    latest_dec: dict[str, dict] = {}
    for dec in sorted(decisions, key=lambda x: str(x.get("at") or "")):
        if dec.get("form"):
            latest_dec[str(dec["form"])] = dec
    for dec in latest_dec.values():
        f = dec.get("form")
        when = dt.date.fromisoformat(str(dec.get("at"))[:10]) if dec.get("at") else today
        if dec.get("decision") == "做":
            chosen.add(f)
        elif dec.get("decision") == "不做" and (today - when).days < SKIP_DAYS:
            prev_lv = dec.get("levels") or {}
            now_lv = next((p["levels"] for p in pool if p["form"] == f), {})
            if not any((now_lv.get(k) or 0) > (prev_lv.get(k) or 0) for k in WEIGHTS):
                skipped.add(f)

    pool.sort(key=lambda p: (-p["total"], -p["_t1"], -p["_t2"]))
    top, per_need = [], {}
    for p in pool:
        if p["blocked"] or p["form"] in chosen or p["form"] in skipped or len(p["missing"]) == len(WEIGHTS):
            continue
        if per_need.get(p["need"], 0) >= PER_NEED:
            continue
        per_need[p["need"]] = per_need.get(p["need"], 0) + 1
        top.append(p["form"])
        if len(top) >= args.top:
            break

    for p in pool:
        p.pop("_t1", None)
        p.pop("_t2", None)

    out_dir = home / "merge"
    res = {
        "schema": "select.merge.v1",
        "date": args.date,
        "weights": WEIGHTS,
        "inputs": {
            "early": (early or {}).get("data_date"),
            "deep": (deep or {}).get("date"),
            "jiu": (jiu or {}).get("date"),
        },
        "top": top,
        "chosen": sorted(chosen),
        "skipped": sorted(skipped),
        "pool": pool,
    }
    cm.write_private(out_dir / f"{args.date}.json", json.dumps(res, ensure_ascii=False, indent=2))

    by = {p["form"]: p for p in pool}
    md = [
        f"# 选品确认台（合并 Top {args.top}）{args.date}",
        "",
        f"输入：早线 {res['inputs']['early']}，深线 {res['inputs']['deep']}，久线 {res['inputs']['jiu']}。权重 40/30/30。",
        "",
        "| 名次 | 样子 | 所属需求 | 总分 | 久 | 早 | 深 | 缺项 | 预警标红 | 硬门槛 |",
        "|---|---|---|---:|---|---|---|---|---|---|",
    ]
    for i, f in enumerate(top, 1):
        p = by[f]
        lv = p["levels"]
        gate_str = "全过" if all(v == "过" for v in p["gates"].values()) else "待核"
        md.append(
            f"| {i} | {p['form']} {p['name']} | {p['need_name']} | {p['total']} | "
            f"{lv['jiu'] if lv['jiu'] is not None else '缺'} | "
            f"{lv['early'] if lv['early'] is not None else '缺'} | "
            f"{lv['deep'] if lv['deep'] is not None else '缺'} | "
            f"{'、'.join(LABELS[k] for k in p['missing']) or '—'} | "
            f"{'；'.join(p['red']) or '—'} | {gate_str} |"
        )
    blocked = [p for p in pool if p["blocked"]]
    if blocked:
        md += ["", "## 硬门槛拦截清单", ""]
        for p in blocked:
            md.append(f"- `{p['form']}` {p['name']}（总分 {p['total']}）：拦截项={'、'.join(p['blocked'])}")
    cm.write_private(out_dir / f"{args.date}.md", "\n".join(md) + "\n")
    print(f"合并 {args.date}：候选 {len(pool)} 种，拦截 {len(blocked)} 种，上台 {len(top)} 张；写入 {out_dir}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
