#!/usr/bin/env python3
"""Upper Layer 1: Bilateral customs trend screening (HS 2-digit chapters x target markets).

Combines:
  1. Exporter monthly customs CSVs ($SELECT_HOME/customs/cn-export-*.csv)
  2. Target-country total monthly imports from UN Comtrade public preview API (AG2)
     plus optional mirror imports for non-reporting markets.

Usage:
    python3 -I scripts/layer1_customs.py fetch-imports [--start 202401]
    python3 -I scripts/layer1_customs.py fetch-mirror [--start 202401]
    python3 -I scripts/layer1_customs.py analyze [--min-export 50000000]
"""
from __future__ import annotations

import argparse
import csv
import datetime as dt
import http.client
import io
import json
import sys
import time
import urllib.error
import urllib.request
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import common as cm
from stats_lite import judge_monthly_series

CN_CODE = {
    "502": "美国",
    "429": "墨西哥",
    "344": "俄罗斯",
    "303": "英国",
    "304": "德国",
    "331": "瑞士",
    "131": "沙特",
    "138": "阿联酋",
}
UN_CODE = {
    "美国": "842",
    "墨西哥": "484",
    "英国": "826",
    "德国": "276",
    "瑞士": "757",
    "沙特": "682",
}
MARKETS = ["美国", "墨西哥", "俄罗斯", "英国", "德国", "瑞士", "沙特", "阿联酋"]
MIRROR = {"俄罗斯": "643", "阿联酋": "784"}
MIRROR_REPORTERS = {
    "俄罗斯": ["276", "792", "398", "699", "380", "410", "392", "842", "250", "528"],
    "阿联酋": ["699", "842", "392", "276", "826", "682", "792", "380", "250", "410"],
}
CH_L1 = {
    "23": "宠物（宠物食品，混）",
    "33": "美妆个护",
    "34": "健康家居日用（混）",
    "39": "塑料制品（多一级，混）",
    "42": "服装鞋包首饰（箱包）",
    "44": "家居（木制品，混）",
    "57": "家居（地毯）",
    "61": "服装鞋包首饰（针织服装）",
    "62": "服装鞋包首饰（梭织服装）",
    "63": "家居（家纺）",
    "64": "服装鞋包首饰（鞋）",
    "65": "服装鞋包首饰（帽）",
    "67": "美妆个护（假发、假睫毛）",
    "69": "厨房餐饮（陶瓷）",
    "70": "厨房餐饮（玻璃器皿，混）",
    "71": "服装鞋包首饰（首饰）",
    "73": "厨房餐饮／工具家装（钢铁制品，混）",
    "76": "厨房餐饮（铝制品，混）",
    "82": "工具家装（工具、刀具）",
    "83": "工具家装（五金，混）",
    "84": "电脑／家电／工业（混）",
    "85": "电子／手机／家电（混）",
    "87": "汽车及零部件（混）",
    "90": "相机摄影／健康（光学、医疗，混）",
    "91": "服装鞋包首饰（钟表）",
    "92": "乐器",
    "94": "家居（家具、灯具、床垫）",
    "95": "玩具／运动户外／游戏",
    "96": "办公／美妆个护（杂项）",
}

RETRY_WAITS = (15, 30, 60)
RETRY_AFTER_MAX = 180
GIVE_UP_STREAK = 2
COMTRADE_PREVIEW = "https://comtradeapi.un.org/public/v1/preview/C/M/HS"


class FetchGaveUp(Exception):
    """Raised when retries are exhausted."""


def _retry_after(err: urllib.error.HTTPError) -> int | None:
    raw = (err.headers.get("Retry-After") if err.headers else "") or ""
    raw = raw.strip()
    return min(int(raw), RETRY_AFTER_MAX) if raw.isascii() and raw.isdigit() else None


def _http_get(url: str, label: str = "", timeout: int = 60) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": "crossborder-product-selection/1.0"})
    for attempt in range(len(RETRY_WAITS) + 1):
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return resp.read()
        except urllib.error.HTTPError as exc:
            if exc.code != 429 and not (500 <= exc.code <= 599):
                raise
            wait = _retry_after(exc) if exc.code == 429 else None
            msg = f"HTTP {exc.code}"
            last_exc: Exception = exc
            exc.close()
        except (OSError, http.client.HTTPException) as exc:
            wait = None
            msg = str(exc) or type(exc).__name__
            last_exc = exc
        if attempt == len(RETRY_WAITS):
            raise FetchGaveUp(msg) from last_exc
        secs = RETRY_WAITS[attempt] if wait is None else wait
        print(f"{label} 第 {attempt + 1} 次重试：{msg}，等待 {secs}s", flush=True)
        time.sleep(secs)
    raise FetchGaveUp("retries exhausted")


def _month_range(start_yyyymm: str) -> list[str]:
    y, m = int(start_yyyymm[:4]), int(start_yyyymm[4:6])
    today = dt.date.today()
    out: list[str] = []
    while (y, m) < (today.year, today.month):
        out.append(f"{y}{m:02d}")
        y, m = (y + 1, 1) if m == 12 else (y, m + 1)
    return out


def cmd_fetch_imports(args: argparse.Namespace) -> int:
    home = cm.get_home()
    raw_dir = home / "upper" / "raw" / "comtrade-ag2"
    raw_dir.mkdir(parents=True, exist_ok=True)
    reps = ",".join(UN_CODE.values())
    months = _month_range(args.start)
    ok, fail, streak = 0, 0, 0
    for p in months:
        target = raw_dir / f"{p}.json"
        if target.exists() and not args.force:
            ok += 1
            continue
        url = f"{COMTRADE_PREVIEW}?reporterCode={reps}&period={p}&partnerCode=0&cmdCode=AG2&flowCode=M"
        try:
            body = _http_get(url, label=f"comtrade {p}")
            parsed = json.loads(body.decode("utf-8"))
            cm.write_private(target, json.dumps(parsed, ensure_ascii=False))
            n = len(parsed.get("data") or [])
            print(f"Comtrade {p}：{n} 条")
            ok += 1
            streak = 0
            time.sleep(1.2)
        except (FetchGaveUp, urllib.error.URLError, ValueError) as exc:
            print(f"Comtrade {p} 跳过：{exc}")
            fail += 1
            streak += 1
            if streak >= GIVE_UP_STREAK:
                print("连续拉取失败，提前停止，已拉取文件保留。")
                break
    return 0 if fail == 0 else (3 if ok > 0 else 1)


def cmd_fetch_mirror(args: argparse.Namespace) -> int:
    home = cm.get_home()
    raw_dir = home / "upper" / "raw" / "comtrade-mirror"
    raw_dir.mkdir(parents=True, exist_ok=True)
    months = _month_range(args.start)
    ok, fail = 0, 0
    for mk, partner in MIRROR.items():
        reps = ",".join(MIRROR_REPORTERS[mk])
        streak = 0
        for p in months:
            target = raw_dir / f"{mk}-{p}.json"
            if target.exists() and not args.force:
                ok += 1
                continue
            url = f"{COMTRADE_PREVIEW}?reporterCode={reps}&period={p}&partnerCode={partner}&cmdCode=AG2&flowCode=X"
            try:
                body = _http_get(url, label=f"mirror {mk} {p}")
                parsed = json.loads(body.decode("utf-8"))
                cm.write_private(target, json.dumps(parsed, ensure_ascii=False))
                print(f"Mirror {mk} {p}：{len(parsed.get('data') or [])} 条")
                ok += 1
                streak = 0
                time.sleep(1.2)
            except (FetchGaveUp, urllib.error.URLError, ValueError) as exc:
                print(f"Mirror {mk} {p} 跳过：{exc}")
                fail += 1
                streak += 1
                if streak >= GIVE_UP_STREAK:
                    break
    return 0 if fail == 0 else (3 if ok > 0 else 1)


def _decode_csv(raw: bytes) -> str:
    for enc in ("utf-8-sig", "gbk", "gb18030"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", errors="replace")


def _read_exporter_csv(src_dir: Path) -> dict[tuple[str, str], dict[str, float]]:
    series: dict[tuple[str, str], dict[str, float]] = {}
    if not src_dir.exists():
        return series
    for path in sorted(src_dir.glob("*.csv")):
        text = _decode_csv(path.read_bytes())
        for row in list(csv.reader(io.StringIO(text)))[1:]:
            if len(row) < 6 or not row[0].strip().isdigit():
                continue
            ym = row[0].strip()
            ch = row[1].strip().zfill(2)
            mk = CN_CODE.get(row[3].strip()) or row[4].strip()
            if mk not in MARKETS:
                continue
            val = cm.parse_num(row[5])
            if val is None:
                continue
            series.setdefault((mk, ch), {})[f"{ym[:4]}-{ym[4:6]}"] = val
    return series


def _read_comtrade(raw_dir: Path) -> dict[tuple[str, str], dict[str, float]]:
    series: dict[tuple[str, str], dict[str, float]] = {}
    if not raw_dir.exists():
        return series
    inv = {v: k for k, v in UN_CODE.items()}
    for path in sorted(raw_dir.glob("*.json")):
        doc = json.loads(path.read_text(encoding="utf-8"))
        for r in doc.get("data") or []:
            mk = inv.get(str(r.get("reporterCode")))
            if not mk or r.get("primaryValue") is None:
                continue
            p = str(r.get("period"))
            ch = str(r.get("cmdCode")).zfill(2)
            series.setdefault((mk, ch), {})[f"{p[:4]}-{p[4:6]}"] = float(r["primaryValue"])
    return series


def _read_mirror(
    raw_dir: Path, exporter: dict[tuple[str, str], dict[str, float]]
) -> tuple[dict[tuple[str, str], dict[str, float]], dict]:
    out: dict[tuple[str, str], dict[str, float]] = {}
    meta: dict[str, dict] = {}
    if not raw_dir.exists():
        return out, meta
    for mk in MIRROR:
        per: dict[str, dict[tuple[str, str], float]] = {}
        for path in sorted(raw_dir.glob(f"{mk}-*.json")):
            doc = json.loads(path.read_text(encoding="utf-8"))
            for r in doc.get("data") or []:
                if r.get("primaryValue") is None:
                    continue
                p = str(r.get("period"))
                ym = f"{p[:4]}-{p[4:6]}"
                per.setdefault(str(r.get("reporterCode")), {})[
                    (str(r.get("cmdCode")).zfill(2), ym)
                ] = float(r["primaryValue"])
        months_of = {rep: sorted({m for _, m in d}) for rep, d in per.items()}
        latest = max((ms[-1] for ms in months_of.values() if ms), default=None)
        if not latest:
            meta[mk] = {"reporters": [], "months": [], "why": "无镜像数据"}
            continue
        ly, lm = int(latest[:4]), int(latest[5:])
        cutoff = f"{ly - 1 if lm <= 6 else ly}-{(lm - 6) % 12 or 12:02d}"
        keep = [rep for rep, ms in months_of.items() if len(ms) >= 24 and ms[-1] >= cutoff]
        common = sorted(set.intersection(*(set(months_of[r]) for r in keep))) if keep else []
        meta[mk] = {
            "reporters": keep,
            "dropped": sorted(set(months_of) - set(keep)),
            "months": [common[0], common[-1]] if common else [],
        }
        for ch in {c for d in per.values() for c, _ in d}:
            agg = {
                m: sum(per[r].get((ch, m), 0.0) for r in keep) + exporter.get((mk, ch), {}).get(m, 0.0)
                for m in common
            }
            if agg:
                out[(mk, ch)] = agg
    return out, meta


def _longest_tail_run(series: dict[str, float]) -> list[str]:
    run: list[str] = []
    for ym in sorted(series):
        if run:
            y, m = int(run[-1][:4]), int(run[-1][5:])
            y, m = (y + 1, 1) if m == 12 else (y, m + 1)
            if ym != f"{y}-{m:02d}":
                run = []
        run.append(ym)
    return run


def _eval_series(series: dict[str, float]) -> dict:
    run = _longest_tail_run(series)
    if not run:
        return {"state": "不知道", "months": 0}
    vals = [series[p] for p in run]
    res = judge_monthly_series(vals)
    res.update({"first": run[0], "last": run[-1], "last12": sum(vals[-12:]) if len(vals) >= 12 else None})
    return res


def _is_up(j: dict) -> bool | None:
    st = str(j.get("state", ""))
    if st.startswith("不知道"):
        return None
    yoy = j.get("yoy_12m")
    return st.startswith("涨") and (yoy is None or yoy > 0)


def _pct(x: float | None) -> str:
    return "—" if x is None else format(x, "+.0%")


def _render_md(res: dict) -> str:
    cn_rng = f"{res['cn_months'][0]}～{res['cn_months'][-1]}" if res["cn_months"] else "无"
    un_rng = f"{res['un_months'][0]}～{res['un_months'][-1]}" if res["un_months"] else "无"
    lines = [
        f"# 第一层：导出国出口 ＋ 目标国总进口（2 位 HS 章）{res['date']}",
        "",
        f"导出国出口：{cn_rng}；目标国总进口：{un_rng}（UN Comtrade）。",
        "判法：满 24 月先 STL 去季节再做 Mann-Kendall（p < 0.10）且 12 月同比 > 0 才算涨；双边同涨为「信号」。",
        "",
    ]
    order = {"信号": 0, "信号（只有一半）": 1, "出口国在抢份额": 2, "市场在涨，出口国未跟上": 3}
    for mk in MARKETS:
        rows = [
            c
            for c in res["cells"]
            if c["market"] == mk and c["l1"] != "未映射一级" and c["verdict"] in order
        ]
        rows.sort(key=lambda c: (order[c["verdict"]], -(c["cn"].get("yoy_12m") or 0)))
        lines += [
            f"## {mk}",
            "",
            "| HS 章 | 对应一级 | 判定 | 出口近 12 月（百万美元） | 出口同比 | 总进口同比 | 出口国占比 |",
            "|---|---|---|---|---|---|---|",
        ]
        if not rows:
            lines.append("| — | 暂无显著上涨章节 | | | | | |")
        for c in rows:
            share = "—" if c["cn_share_12m"] is None else f"{c['cn_share_12m']:.0%}"
            lines.append(
                f"| {c['ch']} | {c['l1']} | {c['verdict']} | {(c['cn'].get('last12') or 0) / 1e6:,.1f} | "
                f"{_pct(c['cn'].get('yoy_12m'))} | {_pct(c['imp'].get('yoy_12m'))} | {share} |"
            )
        lines.append("")
    return "\n".join(lines)


def cmd_analyze(args: argparse.Namespace) -> int:
    home = cm.get_home()
    cn = _read_exporter_csv(home / "customs")
    un = _read_comtrade(home / "upper" / "raw" / "comtrade-ag2")
    mirror, mirror_meta = _read_mirror(home / "upper" / "raw" / "comtrade-mirror", cn)
    chapters = sorted({c for _, c in cn} | {c for _, c in un})
    cells = []
    for mk in MARKETS:
        for ch in chapters:
            jc = _eval_series(cn.get((mk, ch), {}))
            if mk in UN_CODE:
                ju = _eval_series(un.get((mk, ch), {}))
            elif mk in MIRROR and mirror.get((mk, ch)):
                ju = {**_eval_series(mirror[(mk, ch)]), "mirror": True}
            else:
                ju = {"state": "没有", "months": 0, "why": "无总进口及镜像数据"}
            has_imp = mk in UN_CODE or bool(ju.get("mirror"))
            uc, uu = _is_up(jc), (_is_up(ju) if has_imp else None)
            big = (jc.get("last12") or 0) >= args.min_export
            if not big:
                verdict = "量太小"
            elif not has_imp:
                verdict = "信号（只有一半）" if uc else ("不知道" if uc is None else "没有")
            elif uc is None or uu is None:
                verdict = "不知道"
            elif uc and uu:
                verdict = "信号"
            elif uc:
                verdict = "出口国在抢份额"
            elif uu:
                verdict = "市场在涨，出口国未跟上"
            else:
                verdict = "没有"
            share = None
            if mk in UN_CODE and jc.get("last12") and ju.get("last12"):
                share = round(jc["last12"] / ju["last12"], 3)
            cells.append(
                {
                    "market": mk,
                    "ch": ch,
                    "l1": CH_L1.get(ch, "未映射一级"),
                    "verdict": verdict,
                    "cn": jc,
                    "imp": ju,
                    "cn_share_12m": share,
                }
            )
    today = args.date or dt.date.today().isoformat()
    res = {
        "schema": "select.layer1.v1",
        "date": today,
        "min_export": args.min_export,
        "cells": cells,
        "mirror": mirror_meta,
        "cn_months": sorted({p for s in cn.values() for p in s}),
        "un_months": sorted({p for s in un.values() for p in s}),
    }
    out_dir = home / "layer1"
    cm.write_private(out_dir / f"{today}.json", json.dumps(res, ensure_ascii=False, indent=2))
    cm.write_private(out_dir / f"{today}.md", _render_md(res))
    cnt = Counter(c["verdict"] for c in cells if c["l1"] != "未映射一级")
    summary = "，".join(f"{k} {v}" for k, v in cnt.most_common()) or "无记录"
    print(f"第一层 {today}：{summary}；写入 {out_dir}")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description="上层第一层：海关双边趋势筛选")
    sub = ap.add_subparsers(dest="cmd", required=True)

    f1 = sub.add_parser("fetch-imports", help="拉取 UN Comtrade 各国总进口（AG2）")
    f1.add_argument("--start", default="202401")
    f1.add_argument("--force", action="store_true")
    f1.set_defaults(fn=cmd_fetch_imports)

    f2 = sub.add_parser("fetch-mirror", help="拉取不报关国家的镜像出口数据")
    f2.add_argument("--start", default="202401")
    f2.add_argument("--force", action="store_true")
    f2.set_defaults(fn=cmd_fetch_mirror)

    an = sub.add_parser("analyze", help="执行双边趋势分析")
    an.add_argument("--min-export", type=float, default=50_000_000.0)
    an.add_argument("--date", default=None)
    an.set_defaults(fn=cmd_analyze)

    args = ap.parse_args()
    return args.fn(args)


if __name__ == "__main__":
    sys.exit(main())
