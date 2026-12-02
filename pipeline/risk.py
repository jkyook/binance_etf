"""월간 바스켓 수익으로 변동성·상관을 재고, 위험균등 비중과 한도를 정한다.

일일 장부와 규칙 검증(backtest)이 같은 함수를 쓴다.
"""
from __future__ import annotations

import math
from typing import Any, Dict, List, Optional

from pipeline.config import (
    CORR,
    DUST,
    EQUITY_SLEEVES,
    GROSS_CAP,
    HEDGE_CORR_FULL,
    HEDGE_CORR_ZERO,
    HEDGE_SLEEVE,
    HISTORY_START,
    LOOKBACK_MONTHS,
    MAX_WEIGHT,
    MIN_MONTHS,
    SLEEVE_ORDER,
    TARGET_VOL,
)
from pipeline.signals import num


def month_levels(sleeve: Dict[str, Any]) -> Dict[str, float]:
    levels: Dict[str, float] = {}
    for row in sleeve.get("history_basket") or []:
        if not isinstance(row, dict):
            continue
        month = str(row.get("d") or "")[:7]
        value = num(row.get("v"))
        if len(month) == 7 and value is not None and value > 0:
            levels[month] = value
    return levels


def long_run_return(sleeve: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """바스켓 전체 이력의 연복리 수익. 이력이 짧으면 None."""
    levels = month_levels(sleeve)
    months = sorted(levels)
    n = len(months) - 1
    if n < 1:
        return None
    cagr = (levels[months[-1]] / levels[months[0]]) ** (12.0 / n) - 1.0
    return {"cagr": cagr, "months": n, "start": months[0], "end": months[-1]}


def monthly_returns(
    sleeves: Dict[str, Dict[str, Any]], start: str = HISTORY_START
) -> Optional[Dict[str, Any]]:
    """모든 바스켓이 다 있는 달만 골라 단순 월수익을 만든다. ends[i] 는 i번째 수익이 끝나는 달."""
    levels = {code: month_levels(sleeves.get(code) or {}) for code in SLEEVE_ORDER}
    common = None
    for code in SLEEVE_ORDER:
        months = {month for month in levels[code] if month >= start}
        common = months if common is None else common & months
    months = sorted(common or [])
    if len(months) < MIN_MONTHS + 1:
        return None
    simple = {
        code: [
            levels[code][b] / levels[code][a] - 1.0 for a, b in zip(months, months[1:])
        ]
        for code in SLEEVE_ORDER
    }
    return {"start": months[0], "end": months[-1], "ends": months[1:], "simple": simple}


def window_stats(
    simple: Dict[str, List[float]], end: int, look: int = LOOKBACK_MONTHS
) -> Dict[str, Any]:
    """ends[end-look:end] 구간의 연 변동성·상관·연수익. end 달의 수익은 쓰지 않는다."""
    lo = max(0, end - look)
    count = end - lo
    logs = {
        code: [math.log(1.0 + value) for value in simple[code][lo:end]]
        for code in SLEEVE_ORDER
    }
    means = {code: sum(logs[code]) / count for code in SLEEVE_ORDER}
    sds = {}
    for code in SLEEVE_ORDER:
        var = sum((value - means[code]) ** 2 for value in logs[code]) / max(
            1, count - 1
        )
        sds[code] = math.sqrt(max(var, 0.0))
    corr: Dict[str, Dict[str, float]] = {code: {} for code in SLEEVE_ORDER}
    for left in SLEEVE_ORDER:
        for right in SLEEVE_ORDER:
            if left == right:
                corr[left][right] = 1.0
                continue
            if sds[left] <= 0 or sds[right] <= 0:
                corr[left][right] = 0.0
                continue
            cov = sum(
                (logs[left][i] - means[left]) * (logs[right][i] - means[right])
                for i in range(count)
            ) / max(1, count - 1)
            corr[left][right] = cov / (sds[left] * sds[right])
    equity = [
        sum(simple[code][i] for code in EQUITY_SLEEVES) / len(EQUITY_SLEEVES)
        for i in range(lo, end)
    ]
    hedge = simple[HEDGE_SLEEVE][lo:end]
    return {
        "n": count,
        "vol": {code: sds[code] * math.sqrt(12.0) for code in SLEEVE_ORDER},
        "ann_return": {
            code: math.exp(means[code] * 12.0) - 1.0 for code in SLEEVE_ORDER
        },
        "corr": corr,
        "hedge_corr": _pearson(hedge, equity),
    }


def _pearson(left: List[float], right: List[float]) -> Optional[float]:
    count = len(left)
    if count < 3 or len(right) != count:
        return None
    mean_l = sum(left) / count
    mean_r = sum(right) / count
    var_l = sum((value - mean_l) ** 2 for value in left)
    var_r = sum((value - mean_r) ** 2 for value in right)
    if var_l <= 0 or var_r <= 0:
        return None
    cov = sum((a - mean_l) * (b - mean_r) for a, b in zip(left, right))
    return cov / math.sqrt(var_l * var_r)


def hedge_scale(hedge_corr: Optional[float]) -> float:
    """TMF 위험 예산 비율 0~1. 상관이 낮을수록(음수일수록) 크다."""
    if hedge_corr is None:
        return 0.0
    span = HEDGE_CORR_ZERO - HEDGE_CORR_FULL
    return max(0.0, min(1.0, (HEDGE_CORR_ZERO - hedge_corr) / span))


def hedge_allowed(hedge_corr: Optional[float]) -> bool:
    return hedge_scale(hedge_corr) > 0.0


def port_vol(
    weights: Dict[str, float],
    vols: Dict[str, float],
    corr: Optional[Dict[str, Dict[str, float]]] = None,
) -> float:
    matrix = corr or CORR
    variance = 0.0
    for left in SLEEVE_ORDER:
        for right in SLEEVE_ORDER:
            pair = matrix.get(left) or {}
            variance += (
                weights.get(left, 0.0)
                * weights.get(right, 0.0)
                * vols.get(left, 0.0)
                * vols.get(right, 0.0)
                * float(pair.get(right, CORR[left][right]))
            )
    return math.sqrt(max(variance, 0.0))


def equal_risk_weights(
    vols: Dict[str, float],
    corr: Dict[str, Dict[str, float]],
    codes: Optional[List[str]] = None,
    budgets: Optional[Dict[str, float]] = None,
) -> Dict[str, float]:
    """롱온리 위험균등(위험 예산). 순환 좌표하강으로 풀어 음의 상관에서도 수렴한다.

    min ½·wᵀΣw − Σ bᵢ·log wᵢ 의 해를 합 1로 정규화한다.
    """
    use = [code for code in (codes or SLEEVE_ORDER) if vols.get(code, 0.0) > 0]
    out = {code: 0.0 for code in SLEEVE_ORDER}
    if not use:
        return out
    raw_budget = {code: max(0.0, (budgets or {}).get(code, 1.0)) for code in use}
    use = [code for code in use if raw_budget[code] > 0]
    if not use:
        return out
    total_budget = sum(raw_budget[code] for code in use)
    budget = {code: raw_budget[code] / total_budget for code in use}
    cov = {a: {b: vols[a] * vols[b] * corr[a][b] for b in use} for a in use}
    inverse = {code: 1.0 / vols[code] for code in use}
    scale = sum(inverse.values())
    weights = {code: inverse[code] / scale for code in use}
    for _ in range(500):
        moved = 0.0
        for code in use:
            other = sum(cov[code][peer] * weights[peer] for peer in use if peer != code)
            diag = cov[code][code]
            new = (-other + math.sqrt(other * other + 4.0 * diag * budget[code])) / (
                2.0 * diag
            )
            moved = max(moved, abs(new - weights[code]))
            weights[code] = new
        if moved < 1e-12:
            break
    total = sum(weights.values())
    for code in use:
        out[code] = weights[code] / total
    return out


def risk_contributions(
    weights: Dict[str, float], vols: Dict[str, float], corr: Dict[str, Dict[str, float]]
) -> Dict[str, float]:
    total = port_vol(weights, vols, corr)
    out = {}
    for left in SLEEVE_ORDER:
        marginal = sum(
            weights.get(right, 0.0) * vols[left] * vols[right] * corr[left][right]
            for right in SLEEVE_ORDER
        )
        out[left] = (
            (weights.get(left, 0.0) * marginal / (total * total)) if total > 0 else 0.0
        )
    return out


def scale_weights(
    weights: Dict[str, float],
    vols: Dict[str, float],
    corr: Optional[Dict[str, Dict[str, float]]] = None,
) -> Dict[str, float]:
    """총노출·예상 변동성·종목 한도 안으로 같은 비율씩 줄인다. 키우지는 않는다.

    한도 값이 1.0(100%) 이상이면 해당 축약은 사실상 꺼진 것과 같다.
    종목 한도를 먼저 자르면 합 100%인 구성에서 한도를 넘는 슬리브끼리 차이가 사라진다.
    """
    scaled = {key: weights.get(key, 0.0) for key in SLEEVE_ORDER}
    gross = sum(abs(value) for value in scaled.values())
    if GROSS_CAP < 1.0 - 1e-12 and gross > GROSS_CAP and gross > 0:
        factor = GROSS_CAP / gross
        scaled = {key: value * factor for key, value in scaled.items()}
    vol = port_vol(scaled, vols, corr)
    if TARGET_VOL < 1.0 - 1e-12 and vol > TARGET_VOL and vol > 0:
        factor = TARGET_VOL / vol
        scaled = {key: value * factor for key, value in scaled.items()}
    if MAX_WEIGHT < 1.0 - 1e-12:
        scaled = {
            key: max(-MAX_WEIGHT, min(MAX_WEIGHT, value))
            for key, value in scaled.items()
        }
    return {key: (0.0 if abs(value) < DUST else value) for key, value in scaled.items()}


def base_allocation(
    vols: Dict[str, float],
    corr: Dict[str, Dict[str, float]],
    hedge_corr: Optional[float],
) -> Dict[str, Any]:
    """TMF 위험 예산을 상관으로 정한 뒤 위험균등. 기대수익은 넣지 않는다."""
    codes = list(SLEEVE_ORDER)
    scale = hedge_scale(hedge_corr)
    if scale <= 0:
        codes = [code for code in codes if code != HEDGE_SLEEVE]
    budgets = {code: 1.0 for code in codes}
    if scale > 0:
        budgets[HEDGE_SLEEVE] = scale
    return {
        "weights": equal_risk_weights(vols, corr, codes, budgets),
        "hedge_on": scale > 0,
        "hedge_scale": scale,
        "hedge_corr": hedge_corr,
    }
