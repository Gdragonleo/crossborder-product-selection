#!/usr/bin/env python3
"""Generate a complete synthetic workspace under SELECT_HOME and optionally run all stages.

All data is synthetic (fictional portable outdoor & home gear) for learning and testing.

Usage:
    python3 -I scripts/init_demo.py [--run-all]
"""
from __future__ import annotations

import argparse
import csv
import datetime as dt
import io
import json
import math
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import common as cm

HERE = Path(__file__).resolve().parent


def _months(start_y: int, start_m: int, count: int) -> list[str]:
    out = []
    y, m = start_y, start_m
    for _ in range(count):
        out.append(f"{y:04d}-{m:02d}")
        y, m = (y + 1, 1) if m == 12 else (y, m + 1)
    return out


def build_demo(home: Path) -> None:
    ms28 = _months(2024, 7, 28)  # 2024-07 .. 2026-10

    # 1. Layer 1 synthetic customs CSV & Comtrade JSON
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["period", "hs2", "chapter_name", "partner_code", "partner_name", "value_usd"])
    comtrade_by_p: dict[str, list[dict]] = {}
    for idx, ym in enumerate(ms28):
        p = ym.replace("-", "")
        season = 1.0 + 0.10 * math.sin(2 * math.pi * idx / 12.0)
        # HS 95 (outdoor/sports) growing steadily in US & MX
        us_exp = round((92_000_000 + idx * 2_400_000) * season)
        us_imp = round((260_000_000 + idx * 5_800_000) * season)
        mx_exp = round((18_000_000 + idx * 700_000) * season)
        mx_imp = round((48_000_000 + idx * 1_500_000) * season)
        # HS 85 flat in DE
        de_exp = round(68_000_000 * season)
        de_imp = round(210_000_000 * season)
        w.writerow([p, "95", "玩具/运动户外", "502", "美国", us_exp])
        w.writerow([p, "95", "玩具/运动户外", "429", "墨西哥", mx_exp])
        w.writerow([p, "85", "电子设备", "304", "德国", de_exp])
        comtrade_by_p.setdefault(p, []).extend(
            [
                {"reporterCode": "842", "period": p, "cmdCode": "95", "primaryValue": us_imp},
                {"reporterCode": "484", "period": p, "cmdCode": "95", "primaryValue": mx_imp},
                {"reporterCode": "276", "period": p, "cmdCode": "85", "primaryValue": de_imp},
            ]
        )
    cm.write_private(home / "customs" / "cn-export-demo.csv", buf.getvalue())
    for p, rows in comtrade_by_p.items():
        cm.write_private(
            home / "upper" / "raw" / "comtrade-ag2" / f"{p}.json",
            json.dumps({"data": rows}, ensure_ascii=False),
        )

    # 2. Layer 2 synthetic L2 sales & crosswalk
    crosswalk = {
        "l1_alias": {},
        "groups": {
            "Sports & Outdoors": {
                "便携露营照明": {"美国": ["Camping Lanterns"], "英国": ["Camping Lanterns"], "德国": ["Camping Laternen"], "墨西哥": ["Linternas de Camping"]},
                "折叠户外椅": {"美国": ["Camping Chairs"], "英国": ["Camping Chairs"], "德国": ["Campingstuehle"], "墨西哥": ["Sillas Plegables"]},
            }
        },
    }
    cm.write_private(home / "layer2-input" / "l2_crosswalk.json", json.dumps(crosswalk, ensure_ascii=False, indent=2))
    l2_rows = {
        "2026-10": {
            "美国": [("Sports & Outdoors", "Camping Lanterns", 145000), ("Sports & Outdoors", "Camping Chairs", 180000)],
            "英国": [("Sports & Outdoors", "Camping Lanterns", 24000), ("Sports & Outdoors", "Camping Chairs", 31000)],
            "德国": [("Sports & Outdoors", "Camping Laternen", 46000), ("Sports & Outdoors", "Campingstuehle", 52000)],
            # MX Camping Lanterns deliberately under-penetrated even after GDP/share normalization -> 会长候选
            "墨西哥": [("Sports & Outdoors", "Linternas de Camping", 1200), ("Sports & Outdoors", "Sillas Plegables", 9500)],
        },
        "2025-10": {
            "美国": [("Sports & Outdoors", "Camping Lanterns", 118000), ("Sports & Outdoors", "Camping Chairs", 172000)],
            "墨西哥": [("Sports & Outdoors", "Linternas de Camping", 780), ("Sports & Outdoors", "Sillas Plegables", 8600)],
        },
    }
    for month, by_site in l2_rows.items():
        for site, entries in by_site.items():
            b = io.StringIO()
            cw = csv.writer(b)
            cw.writerow(["l1", "l2", "units"])
            cw.writerows(entries)
            cm.write_private(home / "layer2-input" / f"monthly-{month}" / f"l2-{site}.csv", b.getvalue())

    # 3. Taxonomy (Needs, Forms, Gates, Flaws)
    needs = {
        "needs": [
            {"id": "N01", "name_zh": "便携露营照明"},
            {"id": "N02", "name_zh": "轻量户外座椅"},
            {"id": "N03", "name_zh": "一次性降温贴"},
        ]
    }
    forms = {
        "exclude_patterns": [r"\breplacement\s+battery\b"],
        "forms": [
            {"id": "F01", "need": "N01", "name_zh": "磁吸充电露营灯", "all": [r"lantern", r"magnet"], "none": [r"string"]},
            {"id": "F02", "need": "N01", "name_zh": "伸缩三脚架营地灯", "all": [r"lantern", r"tripod"], "none": []},
            {"id": "F03", "need": "N02", "name_zh": "超轻折叠月亮椅", "all": [r"folding", r"chair"], "none": []},
            {"id": "F04", "need": "N03", "name_zh": "网红冰感挂脖风扇", "all": [r"neck", r"fan"], "none": []},
        ],
    }
    gates = {
        "F01": {"ip": "过", "banned": "过", "cert": "过", "price_ratio": "过", "why": {"price_ratio": "售价 $24 vs 拿货 $5.5"}},
        "F02": {"ip": "过", "banned": "过", "cert": "待核", "price_ratio": "过", "why": {"cert": "待核电池 UN38.3"}},
        "F03": {"ip": "不过", "banned": "过", "cert": "过", "price_ratio": "过", "why": {"ip": "头部款已注册折叠关节外观专利"}},
        "F04": {"ip": "过", "banned": "过", "cert": "待核", "price_ratio": "待核", "why": {}},
    }
    flaws_f01 = {
        "form": "F01",
        "items": [
            {
                "code": "F01-01",
                "name": "磁铁吸力不足易滑落",
                "how_to_spot": "抱怨磁铁吸不牢或滑落",
                "fix": "能改",
                "fix_why": "更换 N52 强磁并加防滑硅胶圈",
            }
        ],
    }
    flaws_f04 = {
        "form": "F04",
        "items": [
            {
                "code": "F04-01",
                "name": "轻小体积下续航偏短",
                "how_to_spot": "抱怨电池只能用不到 2 小时",
                "fix": "改不了",
                "fix_why": "挂脖重量受限，电池容量已到物理上限",
            }
        ],
    }
    cm.write_private(home / "taxonomy" / "needs.json", json.dumps(needs, ensure_ascii=False, indent=2))
    cm.write_private(home / "taxonomy" / "forms.json", json.dumps(forms, ensure_ascii=False, indent=2))
    cm.write_private(home / "taxonomy" / "gates.json", json.dumps(gates, ensure_ascii=False, indent=2))
    cm.write_private(home / "taxonomy" / "flaws-F01.json", json.dumps(flaws_f01, ensure_ascii=False, indent=2))
    cm.write_private(home / "taxonomy" / "flaws-F04.json", json.dumps(flaws_f04, ensure_ascii=False, indent=2))

    # 4. Jiu Line 28-month inputs
    jiu_n01 = {
        "need": "N01",
        "source": "demo_a",
        "monthly": [{"month": m, "sales": round(42000 + i * 750 + 3000 * math.sin(2 * math.pi * i / 12))} for i, m in enumerate(ms28)],
        "old_products": [{"id": "SKU-OLD-1", "listed": "2024-02-01", "last_month_sales": 1800}],
    }
    jiu_n02 = {
        "need": "N02",
        "source": "demo_a",
        "monthly": [{"month": m, "sales": round(30000 * (1.0 + 0.55 * math.sin(2 * math.pi * i / 12)))} for i, m in enumerate(ms28)],
        "old_products": [{"id": "SKU-OLD-2", "listed": "2024-03-01", "last_month_sales": 900}],
    }
    jiu_n03 = {
        "need": "N03",
        "source": "demo_a",
        "monthly": [
            {"month": m, "sales": 95000 if 12 <= i <= 14 else 6500}
            for i, m in enumerate(ms28)
        ],
        "old_products": [],
    }
    for name, doc in (("N01-demo.json", jiu_n01), ("N02-demo.json", jiu_n02), ("N03-demo.json", jiu_n03)):
        cm.write_private(home / "jiu" / "input" / name, json.dumps(doc, ensure_ascii=False, indent=2))

    # 5. Daily snapshots (28 days so early_line and 14-day settle both work!)
    start_d = dt.date(2026, 10, 1)
    for d_off in range(28):
        day = (start_d + dt.timedelta(days=d_off)).isoformat()
        rows = [
            # F01: steadily growing across 6 balanced shops (Top3 < 60%, not crowded) + 2 fresh low-review listings
            {"period_date": day, "product_id": "P101", "title": "Magnetic Camping Lantern Pro", "shop_name": "ShopA", "sales": round(46 * (1.06 ** d_off)), "price": "$24.99", "rating": 4.1, "review_count": 120, "fetched_at": f"{day}T21:00:00"},
            {"period_date": day, "product_id": "P102", "title": "Compact Magnet Tent Lantern", "shop_name": "ShopB", "sales": round(44 * (1.065 ** d_off)), "price": "$22.99", "rating": 4.0, "review_count": 85, "fetched_at": f"{day}T21:00:00"},
            {"period_date": day, "product_id": "P103", "title": "Mini Magnet Lantern LED", "shop_name": "ShopC", "sales": round(42 * (1.07 ** d_off)), "price": "$21.99", "rating": 4.2, "review_count": 42, "fetched_at": f"{day}T21:00:00"},
            {"period_date": day, "product_id": "P104", "title": "Pocket Magnetic Lantern", "shop_name": "ShopD", "sales": round(40 * (1.07 ** d_off)), "price": "$23.50", "rating": 4.3, "review_count": 30, "fetched_at": f"{day}T21:00:00"},
            {"period_date": day, "product_id": "P107", "title": "Clip Magnet Camp Lantern", "shop_name": "ShopM", "sales": round(39 * (1.065 ** d_off)), "price": "$22.50", "rating": 4.1, "review_count": 55, "fetched_at": f"{day}T21:00:00"},
            {"period_date": day, "product_id": "P108", "title": "Mini Tent Magnet Lantern", "shop_name": "ShopN", "sales": round(38 * (1.065 ** d_off)), "price": "$23.00", "rating": 4.2, "review_count": 64, "fetched_at": f"{day}T21:00:00"},
            # F02: fake growth via 30% price slash on day 22 (should be filtered out!)
            {"period_date": day, "product_id": "P201", "title": "Tripod Telescopic Camping Lantern", "shop_name": "ShopE", "sales": 90 if d_off < 22 else 260, "price": "$39.99" if d_off < 22 else "$25.99", "rating": 4.5, "review_count": 210, "fetched_at": f"{day}T21:00:00"},
            {"period_date": day, "product_id": "P202", "title": "Outdoor Tripod Lantern Stand", "shop_name": "ShopF", "sales": 85, "price": "$36.00", "rating": 4.4, "review_count": 140, "fetched_at": f"{day}T21:00:00"},
            # F03: steady high volume but IP blocked in gates.json
            {"period_date": day, "product_id": "P301", "title": "Ultralight Folding Moon Chair", "shop_name": "ShopG", "sales": round(110 * (1.055 ** d_off)), "price": "$34.00", "rating": 4.6, "review_count": 310, "fetched_at": f"{day}T21:00:00"},
            {"period_date": day, "product_id": "P302", "title": "Portable Folding Camp Chair", "shop_name": "ShopH", "sales": round(80 * (1.055 ** d_off)), "price": "$32.00", "rating": 4.5, "review_count": 95, "fetched_at": f"{day}T21:00:00"},
            # F04: fading fad
            {"period_date": day, "product_id": "P401", "title": "Bladeless Cooling Neck Fan", "shop_name": "ShopI", "sales": max(20, 180 - d_off * 5), "price": "$18.99", "rating": 3.4, "review_count": 420, "fetched_at": f"{day}T21:00:00"},
            {"period_date": day, "product_id": "P402", "title": "Portable Mini Neck Fan", "shop_name": "ShopJ", "sales": max(15, 140 - d_off * 4), "price": "$17.99", "rating": 3.5, "review_count": 260, "fetched_at": f"{day}T21:00:00"},
        ]
        if d_off >= 23:
            rows.extend(
                [
                    {"period_date": day, "product_id": "P105", "title": "Rechargeable Magnetic Lantern V2", "shop_name": "ShopK", "sales": 45 + (d_off - 23) * 8, "price": "$24.00", "rating": 4.4, "review_count": 18, "fetched_at": f"{day}T21:00:00"},
                    {"period_date": day, "product_id": "P106", "title": "Waterproof Magnet Tent Lantern", "shop_name": "ShopL", "sales": 38 + (d_off - 23) * 7, "price": "$25.00", "rating": 4.5, "review_count": 12, "fetched_at": f"{day}T21:00:00"},
                ]
            )
        cm.write_private(
            home / "snapshots" / day / "daily-rank.jsonl",
            "\n".join(json.dumps(r, ensure_ascii=False) for r in rows) + "\n",
        )

    # Review tags on latest day
    tags = []
    # F01: 14 bad reviews, 13 cite F01-01 across 3 shops -> Wilson 95% lower > 0.60, fixable -> level 2
    for idx in range(13):
        pid = ("P101", "P102", "P103")[idx % 3]
        tags.append({"product_id": pid, "stars": 2, "who": "露营爱好者", "why_buy": "磁吸方便", "complaint_code": "F01-01", "complaint": "Magnet slips down on vertical pole", "wish": "更强磁铁"})
    tags.append({"product_id": "P101", "stars": 3, "who": "露营爱好者", "why_buy": "轻便", "complaint_code": "其他", "complaint": "Charging cable too short", "wish": "加长线"})
    # F02: 12 positive/good reviews -> 都好 -> level 1
    for idx in range(12):
        tags.append({"product_id": "P201" if idx % 2 == 0 else "P202", "stars": 5, "who": "家庭露营", "why_buy": "高度可调", "complaint_code": "", "complaint": "", "wish": ""})
    # F04: 12 bad reviews, 11 cite F04-01 (改不了) across 2 shops -> level 0
    for idx in range(11):
        tags.append({"product_id": "P401" if idx % 2 == 0 else "P402", "stars": 1, "who": "通勤族", "why_buy": "便携", "complaint_code": "F04-01", "complaint": "Battery dies in 90 minutes", "wish": "更大电池"})
    tags.append({"product_id": "P401", "stars": 2, "who": "通勤族", "why_buy": "降温", "complaint_code": "其他", "complaint": "Hair caught slightly", "wish": "防卷发网"})
    cm.write_private(
        home / "snapshots" / "2026-10-28" / "review-tags.jsonl",
        "\n".join(json.dumps(t, ensure_ascii=False) for t in tags) + "\n",
    )

    # 6. Boom forecast synthetic pool (16 categories x 28 months)
    pool_lines = []
    for i in range(1, 17):
        cid = f"C{i:03d}"
        monthly = []
        for idx, m in enumerate(ms28):
            base = 10000 + i * 300
            val = base * (1.0 + 0.01 * idx)
            # C001 & C002 had confirmed booms after 2-month >=1.5x ramp
            if i in (1, 2) and idx >= 18:
                mult = 1.65 if idx in (18, 19) else 2.4
                val *= mult
            # C003 currently in HIGH tier (last 2 months >= 1.6x, not yet boomed)
            if i == 3 and idx >= 26:
                val *= 1.75
            # C004 currently in MID tier (only last month >= 1.6x)
            if i == 4 and idx == 27:
                val *= 1.65
            # C005 sudden boom without prior ramp -> triggers misses list
            if i == 5 and idx >= 22:
                val *= 2.35
            monthly.append([m, round(val)])
        zh_names = {1: "磁吸露营灯", 2: "便携钛杯", 3: "折叠太阳能板", 4: "静音充气泵", 5: "速干露营毛巾"}
        pool_lines.append(
            json.dumps({"id": cid, "en": f"Category {cid}", "zh": zh_names.get(i, f"合成类目{i}"), "group": "outdoor", "monthly": monthly}, ensure_ascii=False)
        )
    cm.write_private(home / "boom" / "pool.jsonl", "\n".join(pool_lines) + "\n")


def run_step(cmd: list[str]) -> None:
    print(f"\n$ {' '.join(cmd)}")
    proc = subprocess.run(cmd, check=False)
    if proc.returncode != 0:
        raise SystemExit(f"步骤失败（exit {proc.returncode}）：{' '.join(cmd)}")


def main() -> int:
    ap = argparse.ArgumentParser(description="生成脱敏合成演示工作区，并可选一键跑通全链路")
    ap.add_argument("--run-all", action="store_true", help="生成后依次执行全部选品分析脚本")
    args = ap.parse_args()

    home = cm.get_home()
    build_demo(home)
    print(f"已生成合成演示数据 → {home}")

    if args.run_all:
        py = [sys.executable, "-I"]
        steps = [
            py + [str(HERE / "layer1_customs.py"), "analyze", "--date", "2026-10-28"],
            py + [str(HERE / "layer2_gap.py"), "analyze", "--month", "2026-10", "--base", "2025-10", "--date", "2026-10-28"],
            py + [str(HERE / "taxonomy_forms.py"), "init"],
            py + [str(HERE / "taxonomy_forms.py"), "stats"],
            py + [str(HERE / "jiu_line.py"), "--date", "2026-10-28"],
            py + [str(HERE / "early_line.py"), "--date", "2026-10-14"],
            py + [str(HERE / "early_line.py"), "--date", "2026-10-28"],
            py + [str(HERE / "deep_line.py"), "--date", "2026-10-28"],
            py + [str(HERE / "merge_score.py"), "--date", "2026-10-28"],
            py + [str(HERE / "boom_forecast.py"), "events", "--date", "2026-10-28"],
            py + [str(HERE / "boom_forecast.py"), "tiers", "--date", "2026-10-28"],
            py + [str(HERE / "boom_forecast.py"), "misses", "--date", "2026-10-28"],
            py + [str(HERE / "settle.py"), "early", "--asof", "2026-10-28", "--horizon", "14"],
        ]
        for cmd in steps:
            run_step(cmd)
        print(f"\n全链路演示运行完成！所有报告已生成至：{home}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
