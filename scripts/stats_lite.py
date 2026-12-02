"""Zero-dependency core statistics for trend-driven product selection.

- theil_sen: robust slope (Sen 1968), resistant to single-day spikes.
- mann_kendall: non-parametric trend test with tie correction (Mann 1945, Kendall 1975).
- wilson: binomial proportion confidence interval (Wilson 1927), wide on small samples.
- judge_against: compare a confidence interval against a threshold.
- judge_monthly_series: STL seasonal decomposition (when statsmodels is available and
  months >= 24) + Mann-Kendall + Theil-Sen + 12-month YoY.
"""
from __future__ import annotations

import math
from collections import Counter
from statistics import median


def theil_sen(ys: list[float], xs: list[float] | None = None) -> float | None:
    """Return median pairwise slope; None when fewer than 2 points."""
    xs = list(range(len(ys))) if xs is None else xs
    slopes = [
        (ys[j] - ys[i]) / (xs[j] - xs[i])
        for i in range(len(ys))
        for j in range(i + 1, len(ys))
        if xs[j] != xs[i]
    ]
    return median(slopes) if slopes else None


def _norm_cdf(z: float) -> float:
    return 0.5 * (1.0 + math.erf(z / math.sqrt(2.0)))


def mann_kendall(ys: list[float]) -> dict:
    """Return {'s': S, 'z': z, 'p': two-sided p, 'trend': 'up'|'down'|'none'}."""
    vals = [float(y) for y in ys]
    n = len(vals)
    if n < 3:
        return {"s": 0, "z": 0.0, "p": None, "trend": "none"}
    s = sum(
        (vals[j] > vals[i]) - (vals[j] < vals[i])
        for i in range(n)
        for j in range(i + 1, n)
    )
    var = n * (n - 1) * (2 * n + 5) / 18.0
    for t in Counter(vals).values():
        if t > 1:
            var -= t * (t - 1) * (2 * t + 5) / 18.0
    if var <= 0:
        return {"s": s, "z": 0.0, "p": 1.0, "trend": "none"}
    if s > 0:
        z = (s - 1) / math.sqrt(var)
    elif s < 0:
        z = (s + 1) / math.sqrt(var)
    else:
        z = 0.0
    p = 2.0 * (1.0 - _norm_cdf(abs(z)))
    trend = "up" if s > 0 else "down" if s < 0 else "none"
    return {"s": s, "z": z, "p": p, "trend": trend}


def wilson(k: int, n: int, z: float = 1.96) -> tuple[float, float] | None:
    """Wilson score interval for k hits in n trials (default 95%)."""
    if n <= 0:
        return None
    p = k / n
    denom = 1.0 + z * z / n
    center = (p + z * z / (2.0 * n)) / denom
    half = z * math.sqrt(p * (1.0 - p) / n + z * z / (4.0 * n * n)) / denom
    return max(0.0, center - half), min(1.0, center + half)


def judge_against(interval: tuple[float, float] | None, line: float) -> str:
    """Compare interval against threshold: 过 / 不过 / 说不清."""
    if interval is None:
        return "说不清"
    lo, hi = interval
    if lo > line:
        return "过"
    if hi < line:
        return "不过"
    return "说不清"


def judge_monthly_series(vals: list[float], mk_p: float = 0.10) -> dict:
    """Judge trend of a continuous monthly series (months >= 24 uses STL when available)."""
    n = len(vals)
    if n < 12:
        return {"state": "不知道", "months": n, "p": None, "slope": None, "yoy_12m": None}

    yoy = None
    if n >= 24:
        prior = sum(vals[-24:-12])
        recent = sum(vals[-12:])
        if prior > 0:
            yoy = round(recent / prior - 1.0, 4)

    series = [float(v) for v in vals]
    how = "mk"
    if n >= 24:
        try:
            from statsmodels.tsa.seasonal import STL

            res = STL(series, period=12, robust=True).fit()
            series = [float(t) + float(r) for t, r in zip(res.trend, res.resid, strict=True)]
            how = "stl+mk"
        except ImportError:
            how = "mk-no-statsmodels"

    window = series[-24:] if len(series) >= 24 else series
    mk = mann_kendall(window)
    slope = theil_sen(window)
    short_tag = "（短）" if n < 24 else ""
    if mk["p"] is not None and mk["p"] < mk_p:
        base_state = "涨" if mk["trend"] == "up" else "跌" if mk["trend"] == "down" else "平"
    else:
        base_state = "平"
    return {
        "state": base_state + short_tag,
        "months": n,
        "how": how,
        "p": None if mk["p"] is None else round(mk["p"], 4),
        "slope": None if slope is None else round(slope, 2),
        "yoy_12m": yoy,
    }
