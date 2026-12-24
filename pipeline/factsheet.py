"""펀드 공시형 지표. 과거 성과는 규칙 검증(walk_forward) 경로로만 계산한다."""
from __future__ import annotations

import math
from typing import Any, Dict, List, Optional

from pipeline.config import SLEEVE_ORDER


def risk_grade(vol: float) -> Dict[str, str]:
    """국내 집합투자기구 투자위험등급의 변동성 구간과 같은 경계."""
    bands = (
        (0.25, "1등급", "매우 높은 위험"),
        (0.15, "2등급", "높은 위험"),
        (0.10, "3등급", "다소 높은 위험"),
        (0.05, "4등급", "보통 위험"),
        (0.005, "5등급", "낮은 위험"),
    )
    for threshold, grade, name in bands:
        if vol >= threshold:
            return {"grade": grade, "name": name}
    return {"grade": "6등급", "name": "매우 낮은 위험"}


def _compound(values: List[float]) -> float:
    wealth = 1.0
    for value in values:
        wealth *= 1.0 + value
    return wealth


def path_stats(simple: List[float], ends: List[str]) -> Optional[Dict[str, Any]]:
    count = len(simple)
    if count < 2 or len(ends) != count:
        return None
    wealth = 1.0
    peak = 1.0
    peak_at = ends[0]
    maxdd = 0.0
    dd_from = ends[0]
    dd_to = ends[0]
    for ret, month in zip(simple, ends):
        wealth *= 1.0 + ret
        if wealth >= peak:
            peak = wealth
            peak_at = month
        drawdown = wealth / peak - 1.0
        if drawdown < maxdd:
            maxdd = drawdown
            dd_from = peak_at
            dd_to = month
    mean = sum(simple) / count
    var = sum((value - mean) ** 2 for value in simple) / (count - 1)
    vol = math.sqrt(max(var, 0.0)) * math.sqrt(12.0)
    cagr = wealth ** (12.0 / count) - 1.0
    downside = sum(min(0.0, value) ** 2 for value in simple) / count
    down_vol = math.sqrt(downside) * math.sqrt(12.0)
    best_i = max(range(count), key=lambda i: simple[i])
    worst_i = min(range(count), key=lambda i: simple[i])
    return {
        "n_months": count,
        "cagr": cagr,
        "vol": vol,
        "sharpe": (cagr / vol) if vol > 1e-12 else None,
        "sortino": (cagr / down_vol) if down_vol > 1e-12 else None,
        "calmar": (cagr / abs(maxdd)) if maxdd < 0 else None,
        "maxdd": maxdd,
        "maxdd_from": dd_from,
        "maxdd_to": dd_to,
        "best": simple[best_i],
        "best_month": ends[best_i],
        "worst": simple[worst_i],
        "worst_month": ends[worst_i],
        "win_rate": sum(1 for value in simple if value > 0) / float(count),
    }


def _beta(port: List[float], bench: List[float]) -> Optional[float]:
    count = len(port)
    if count < 3 or len(bench) != count:
        return None
    mean_p = sum(port) / count
    mean_b = sum(bench) / count
    var_b = sum((value - mean_b) ** 2 for value in bench) / (count - 1)
    if var_b <= 1e-18:
        return None
    cov = sum(
        (left - mean_p) * (right - mean_b) for left, right in zip(port, bench)
    ) / (count - 1)
    return cov / var_b


def _window(values: List[float], size: int) -> Dict[str, Optional[float]]:
    if len(values) < size:
        return {"cum": None, "ann": None}
    wealth = _compound(values[-size:])
    return {"cum": wealth - 1.0, "ann": wealth ** (12.0 / size) - 1.0}


def _wealth(values: List[float]) -> List[float]:
    level = 1.0
    out = [1.0]
    for value in values:
        level *= 1.0 + value
        out.append(round(level, 4))
    return out


SERIES = ("mix", "order", "order_net")


def build_factsheet(
    wf: Optional[Dict[str, Any]],
    mix: Dict[str, float],
    order: Dict[str, float],
    mu_raw: Dict[str, float],
    mu_shrunk: Dict[str, float],
    funding: Dict[str, float],
    ex_ante_mix: float,
    ex_ante_order: float,
) -> Dict[str, Any]:
    def dot(weights: Dict[str, float], values: Dict[str, float]) -> float:
        return sum(
            weights.get(code, 0.0) * values.get(code, 0.0) for code in SLEEVE_ORDER
        )

    ends = list((wf or {}).get("ends") or [])
    series = {key: list((wf or {}).get(key) or []) for key in SERIES} if ends else {}
    bench = list((wf or {}).get("bench") or [])
    hist: Dict[str, Any] = {}
    for key in SERIES:
        stats = path_stats(series.get(key) or [], ends) if ends else None
        if stats is not None:
            stats["beta"] = _beta(series[key], bench)
        hist[key] = stats

    books = {}
    for key, weights, vol in (
        ("mix", mix, ex_ante_mix),
        ("order", order, ex_ante_order),
    ):
        grade = risk_grade(vol)
        drag = dot(weights, funding)
        books[key] = {
            "expected_raw": dot(weights, mu_raw),
            "expected_shrunk": dot(weights, mu_shrunk),
            "funding": drag,
            "net_raw": dot(weights, mu_raw) - drag,
            "net_shrunk": dot(weights, mu_shrunk) - drag,
            "ex_ante_vol": vol,
            "grade": grade["grade"],
            "grade_name": grade["name"],
            "hist": hist.get(key),
        }
    books["order"]["hist_net"] = hist.get("order_net")

    periods = []
    if ends:
        year = ends[-1][:4]
        ytd: Dict[str, Any] = {"label": "연초 이후"}
        for key in SERIES:
            chosen = [
                value
                for value, month in zip(series[key], ends)
                if month.startswith(year)
            ]
            ytd[key] = (_compound(chosen) - 1.0) if chosen else None
            ytd[key + "_ann"] = None
        periods.append(ytd)
        for label, size in (
            ("1개월", 1),
            ("3개월", 3),
            ("6개월", 6),
            ("1년", 12),
            ("3년", 36),
            ("5년", 60),
            ("10년", 120),
        ):
            row: Dict[str, Any] = {"label": label}
            for key in SERIES:
                window = _window(series[key], size)
                row[key] = window["cum"]
                row[key + "_ann"] = window["ann"] if size >= 12 else None
            periods.append(row)
        full: Dict[str, Any] = {"label": "전체(연)"}
        for key in SERIES:
            full[key] = None
            full[key + "_ann"] = (hist.get(key) or {}).get("cagr")
        periods.append(full)

    path = None
    if ends:
        months = [wf["start"]] + ends
        path = {"months": months}
        for key in SERIES:
            path[key] = _wealth(series[key])
        path["bench"] = _wealth(bench) if len(bench) == len(ends) else None

    return {
        "rf": 0.0,
        "benchmark": "DRAM·ARTY·XBI·XLE·XLP 동일가중",
        "method": "매달 과거 36개월만 보고 비중을 다시 정한 규칙 검증(전망 가감 제외)",
        "books": books,
        "periods": periods,
        "path": path,
        "sample_start": (wf or {}).get("start"),
        "sample_end": (wf or {}).get("end"),
        "n_months": len(ends),
        "turnover_yr": (wf or {}).get("turnover_yr"),
        "exante_vol_avg": (wf or {}).get("exante_vol"),
        "hedge_share": (wf or {}).get("hedge_share"),
        "tmf_avg": (wf or {}).get("tmf_avg"),
    }
