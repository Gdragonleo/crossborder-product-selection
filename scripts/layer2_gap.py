#!/usr/bin/env python3
"""Upper Layer 2: Cross-country L2 gap detection using Driver x GDP-per-capita normalization.

Formula (Method A):
    national_units = platform_l2_units / platform_ecom_share[market]
    per_million_driver = national_units / driver_size[l1, market] * 1e6
    income_adjusted = per_million_driver / (gdp_pc[market] / gdp_pc[base_market])
    ratio = income_adjusted / min(reference_markets_except_self)
    if ratio < half_threshold (default 0.5) and not channel_distorted:
        verdict = "会长（候选）"

Usage:
    python3 -I scripts/layer2_gap.py analyze --month 2026-10 [--base 2025-10]
"""
from __future__ import annotations

import argparse
import csv
import datetime as dt
import json
import re
import sys
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import common as cm

DEFAULT_PROFILE = {
    "base_income_market": "美国",
    "reference_markets": ["美国", "英国", "德国"],
    "half_threshold": 0.5,
    "gdp_pc": {
        "美国": 85000,
        "英国": 52000,
        "德国": 55000,
        "墨西哥": 14000,
        "沙特": 33000,
        "阿联酋": 50000,
    },
    "platform_share": {
        "美国": 0.38,
        "英国": 0.28,
        "德国": 0.60,
        "墨西哥": 0.12,
        "沙特": 0.15,
        "阿联酋": 0.20,
    },
    "share_estimated": ["墨西哥", "沙特", "阿联酋"],
    "drivers": {
        "Automotive": {
            "what": "乘用车保有量",
            "美国": 197000000,
            "英国": 36700000,
            "德国": 49500000,
            "墨西哥": 36900000,
            "沙特": 13800000,
            "阿联酋": 4000000,
        },
        "Pet Supplies": {
            "what": "猫狗只数",
            "美国": 163500000,
            "英国": 26000000,
            "德国": 25700000,
            "墨西哥": 60400000,
        },
        "Baby": {
            "what": "0-14岁人口",
            "美国": 60500000,
            "英国": 11900000,
            "德国": 11620000,
            "墨西哥": 31800000,
            "沙特": 7940000,
            "阿联酋": 1720000,
        },
        "_default": {
            "what": "总人口",
            "美国": 342000000,
            "英国": 69500000,
            "德国": 83600000,
            "墨西哥": 131000000,
            "沙特": 35300000,
            "阿联酋": 11300000,
        },
    },
    "channel_excluded": {
        "*|Grocery & Gourmet Food": "食品饮料以线下商超为主",
        "德国|Beauty & Personal Care": "德国美妆个护以线下药妆店为主",
        "德国|Health & Household": "德国日化保健以线下药妆店为主",
        "美国|Appliances": "美国大家电以线下渠道为主",
    },
}


def _strip_zh_suffix(name: str) -> str:
    return re.sub(r"\s*\([^()]*[\u4e00-\u9fff][^()]*\)\s*$", "", name or "").strip()


def _load_profile(input_dir: Path) -> dict:
    p = input_dir / "country_profile.json"
    if p.exists():
        return json.loads(p.read_text(encoding="utf-8"))
    return DEFAULT_PROFILE


def _load_crosswalk(input_dir: Path) -> tuple[dict[str, str], dict[str, dict[str, dict[str, list[str]]]]]:
    p = input_dir / "l2_crosswalk.json"
    if not p.exists():
        raise SystemExit(f"缺少跨国类目对照表：{p}")
    doc = json.loads(p.read_text(encoding="utf-8"))
    return doc.get("l1_alias") or {}, doc.get("groups") or {}


def _load_month_csvs(input_dir: Path, month: str, alias: dict[str, str]) -> dict:
    """Return site -> l1 -> l2 -> units."""
    agg: dict = defaultdict(lambda: defaultdict(lambda: defaultdict(float)))
    month_dir = input_dir / f"monthly-{month}"
    if not month_dir.exists():
        return agg
    for path in sorted(month_dir.glob("l2-*.csv")):
        site = path.stem.removeprefix("l2-")
        with path.open(encoding="utf-8-sig", newline="") as fh:
            for row in csv.DictReader(fh):
                l1 = _strip_zh_suffix(row.get("l1") or "")
                l1 = alias.get(l1, l1)
                l2 = _strip_zh_suffix(row.get("l2") or "")
                units = cm.parse_num(row.get("units"))
                if l1 and l2 and units is not None:
                    agg[site][l1][l2] += units
    return agg


def _group_sum(agg: dict, site: str, l1: str, names: list[str]) -> float | None:
    l2s = agg.get(site, {}).get(l1, {})
    hits = [l2s[n] for n in names if n in l2s]
    return sum(hits) if hits else None


def _channel_reason(profile: dict, site: str, l1: str) -> str:
    ex = profile.get("channel_excluded") or {}
    return ex.get(f"{site}|{l1}") or ex.get(f"*|{l1}") or ""


def _verdict(x: float | None, refs: list[float], half: float, miss: str) -> tuple[float | None, float | None, str]:
    if x is None:
        return None, None, f"UNKNOWN（{miss or '缺数据'}）"
    if not refs:
        return None, None, "UNKNOWN（参照市场缺此组）"
    ref = min(refs)
    if ref <= 0:
        return ref, None, "UNKNOWN（参照值为 0）"
    ratio = x / ref
    return ref, ratio, ("会长（候选）" if ratio < half else "正常")


def _fmt(v: float | None, spec: str) -> str:
    return "—" if v is None else format(v, spec)


def _render_md(res: dict) -> str:
    lines = [
        f"# 第二层：跨国二级销量与国情折算（{res['month']}）",
        "",
        "口径：`全国口径 = 平台销量 ÷ 平台份额 ÷ 品类驱动量 × 100万 ÷ (本国人均GDP / 基准国人均GDP)`；"
        f"低于所有参照国最低值 {res['half_threshold']:.0%} 且非渠道失真即标「会长（候选）」。",
        "",
    ]
    by_l1: dict[str, list[dict]] = defaultdict(list)
    for c in res["cells"]:
        by_l1[c["l1"]].append(c)
    for l1, rows in by_l1.items():
        lines += [
            f"## {l1}（驱动量：{rows[0]['driver']}）",
            "",
            "| 二级组 | 市场 | 平台销量 | 折算每百万驱动量 | 比参照最低 | 判定 | 估算注记 | 同比 |",
            "|---|---|---:|---:|---:|---|---|---:|",
        ]
        for c in rows:
            est = "、".join(c["est"]) if c["est"] else "—"
            lines.append(
                f"| {c['group']} | {c['market']} | {_fmt(c['units'], ',.0f')} | "
                f"{_fmt(c['per_million_driver'], ',.0f')} | {_fmt(c['ratio'], '.2f')} | "
                f"{c['verdict']} | {est} | {_fmt(c['yoy'], '+.1%')} |"
            )
        lines.append("")
    return "\n".join(lines)


def cmd_analyze(args: argparse.Namespace) -> int:
    home = cm.get_home()
    input_dir = home / "layer2-input"
    profile = _load_profile(input_dir)
    alias, groups = _load_crosswalk(input_dir)
    agg = _load_month_csvs(input_dir, args.month, alias)
    agg_base = _load_month_csvs(input_dir, args.base, alias) if args.base else {}

    gdp_pc = profile["gdp_pc"]
    base_mk = profile.get("base_income_market", "美国")
    income = {k: v / gdp_pc[base_mk] for k, v in gdp_pc.items() if gdp_pc.get(base_mk)}
    shares = profile["platform_share"]
    share_est = set(profile.get("share_estimated") or [])
    refs_list = profile.get("reference_markets") or ["美国", "英国", "德国"]
    half = float(profile.get("half_threshold", 0.5))
    drivers = profile["drivers"]

    sites = sorted(set(agg) | set(shares))
    cells = []
    for l1, gmap in groups.items():
        drv = drivers.get(l1) or drivers["_default"]
        for gname, by_site in gmap.items():
            units = {s: _group_sum(agg, s, l1, by_site.get(s, [])) for s in sites}
            units_b = {s: _group_sum(agg_base, s, l1, by_site.get(s, [])) for s in sites}
            raw = {s: (units[s] / drv[s] * 1e6 if units[s] is not None and drv.get(s) else None) for s in sites}
            per = {
                s: (
                    raw[s] / shares[s] / income[s]
                    if raw[s] is not None and shares.get(s) and income.get(s)
                    else None
                )
                for s in sites
            }
            ch = {s: _channel_reason(profile, s, l1) for s in sites}
            for s in sites:
                if s not in by_site and units[s] is None:
                    continue
                refs = [per[r] for r in refs_list if r != s and per.get(r) is not None and not ch.get(r)]
                miss = (
                    "本站未映射"
                    if units[s] is None
                    else f"缺{drv['what']}"
                    if not drv.get(s)
                    else "缺平台份额"
                    if not shares.get(s)
                    else "缺人均GDP"
                    if not income.get(s)
                    else ""
                )
                ref_v, ratio, verdict = _verdict(per[s], refs, half, miss)
                if ch[s]:
                    verdict = f"不判（渠道失真：{ch[s]}）"
                yoy = (units[s] / units_b[s] - 1.0) if units[s] is not None and units_b.get(s) else None
                est = ["份额估"] if (s in share_est and units[s] is not None) else []
                cells.append(
                    {
                        "l1": l1,
                        "group": gname,
                        "market": s,
                        "units": units[s],
                        "driver": drv["what"],
                        "per_million_driver": None if per[s] is None else round(per[s], 2),
                        "ref_min": None if ref_v is None else round(ref_v, 2),
                        "ratio": None if ratio is None else round(ratio, 3),
                        "verdict": verdict,
                        "est": est,
                        "yoy": None if yoy is None else round(yoy, 4),
                    }
                )
    today = args.date or dt.date.today().isoformat()
    res = {
        "schema": "select.layer2.v1",
        "date": today,
        "month": args.month,
        "base": args.base,
        "half_threshold": half,
        "reference_markets": refs_list,
        "cells": cells,
    }
    out_dir = home / "layer2"
    cm.write_private(out_dir / f"{today}.json", json.dumps(res, ensure_ascii=False, indent=2))
    cm.write_private(out_dir / f"{today}.md", _render_md(res))
    hits = sum(1 for c in cells if c["verdict"].startswith("会长"))
    print(f"第二层 {today}：共 {len(cells)} 格，会长候选 {hits} 个；写入 {out_dir}")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description="上层第二层：国情驱动量 × 人均 GDP 缺口分析")
    sub = ap.add_subparsers(dest="cmd", required=True)
    an = sub.add_parser("analyze", help="计算各市场二级品类折算销量与会长候选")
    an.add_argument("--month", required=True, help="分析月份 YYYY-MM")
    an.add_argument("--base", default=None, help="同比底月 YYYY-MM（可选）")
    an.add_argument("--date", default=None)
    an.set_defaults(fn=cmd_analyze)
    args = ap.parse_args()
    return args.fn(args)


if __name__ == "__main__":
    sys.exit(main())
