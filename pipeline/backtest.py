"""규칙 검증: 매달 과거 36개월만 보고 비중을 다시 정한 뒤 다음 달 수익을 받는다.

사이트 전망은 과거 기록이 없어 넣지 않는다. 검증하는 것은 위험균등·TMF 조건·한도·비용이다.
펀딩은 오늘 추정치를 과거 전 기간에 적용한 스트레스 값이다.
추세 이탈(trend.exits_at): 직전 10개월 수익이 마이너스인 슬리브는 하한(TREND_EXIT_FLOOR)만 남기고 현금. trend_months=0 이면 끈다.
rate_blocks(rates.blocks_at)를 주면 그 달 TMF 위험 예산을 0으로 둔다(금리 추세 조건).
hedge(SPY 월수익)를 주면 조건부 시장 헤지(직전 10개월 SPY 수익 < 0 이면 주식 비중만큼 숏)를 주문 경로에 더한다.
"""
from __future__ import annotations

from typing import Any, Dict, List, Optional

from pipeline.config import (
    EQUITY_SLEEVES,
    FEE_ONE_WAY,
    LOOKBACK_MONTHS,
    MARKET_HEDGE,
    MARKET_HEDGE_LOOKBACK,
    MARKET_HEDGE_RATIO,
    SLEEVE_ORDER,
    TREND_EXIT_FLOOR,
    TREND_EXIT_LOOKBACK,
)
from pipeline.risk import base_allocation, port_vol, scale_weights, window_stats
from pipeline.trend import exits_at


def walk_forward(
    returns: Dict[str, Any],
    funding: Optional[Dict[str, float]] = None,
    look: int = LOOKBACK_MONTHS,
    hedge: Optional[List[Optional[float]]] = None,
    trend_months: Optional[int] = None,
    reentry_depth: Optional[float] = None,
    exit_floor: Optional[float] = None,
    rate_blocks: Optional[List[bool]] = None,
) -> Optional[Dict[str, Any]]:
    simple = returns["simple"]
    ends = returns["ends"]
    if len(ends) <= look:
        return None
    carry = funding or {}
    order: List[float] = []
    order_net: List[float] = []
    mix: List[float] = []
    bench: List[float] = []
    exante: List[float] = []
    hedge_on: List[bool] = []
    tmf_weight: List[float] = []
    held = {code: 0.0 for code in SLEEVE_ORDER}
    held_hedge = 0.0
    hedge_w: List[float] = []
    gross_w: List[float] = []
    sleeve_w: Dict[str, List[float]] = {code: [] for code in SLEEVE_ORDER}
    turnover = 0.0
    exit_count = 0
    rate_block_count = 0
    trend = TREND_EXIT_LOOKBACK if trend_months is None else trend_months
    floor = TREND_EXIT_FLOOR if exit_floor is None else exit_floor
    for index in range(look, len(ends)):
        stats = window_stats(simple, index, look, returns.get("avail"))
        block = bool(rate_blocks and index < len(rate_blocks) and rate_blocks[index])
        rate_block_count += int(block)
        base = base_allocation(stats["vol"], stats["corr"], stats["hedge_corr"], block)
        target = scale_weights(base["weights"], stats["vol"], stats["corr"])
        exits = exits_at(simple, index, returns.get("avail"), trend, reentry_depth)
        for code in exits:
            if target[code] > 0:
                target[code] = min(target[code], floor)
                exit_count += 1
        short = 0.0
        hedge_ret = 0.0
        if hedge is not None and hedge[index] is not None:
            window = hedge[max(0, index - MARKET_HEDGE_LOOKBACK) : index]
            if len(window) == MARKET_HEDGE_LOOKBACK and all(v is not None for v in window):
                level = 1.0
                for value in window:
                    level *= 1.0 + float(value)
                if level - 1.0 < 0:
                    short = -MARKET_HEDGE_RATIO * sum(max(0.0, target[code]) for code in EQUITY_SLEEVES)
            hedge_ret = float(hedge[index])
        hedge_w.append(short)
        gross_w.append(sum(abs(target[code]) for code in SLEEVE_ORDER) + abs(short))
        trade = sum(abs(target[code] - held[code]) for code in SLEEVE_ORDER) + abs(short - held_hedge)
        turnover += trade
        fee = trade * FEE_ONE_WAY
        gross_ret = (
            sum(target[code] * simple[code][index] for code in SLEEVE_ORDER)
            + short * hedge_ret
            - fee
        )
        cost = (
            sum(target[code] * carry.get(code, 0.0) for code in SLEEVE_ORDER)
            + short * carry.get(MARKET_HEDGE, 0.0)
        ) / 12.0
        order.append(gross_ret)
        order_net.append(gross_ret - cost)
        mix.append(
            sum(base["weights"][code] * simple[code][index] for code in SLEEVE_ORDER)
        )
        bench.append(
            sum(simple[code][index] for code in EQUITY_SLEEVES) / len(EQUITY_SLEEVES)
        )
        exante.append(port_vol(target, stats["vol"], stats["corr"]))
        hedge_on.append(base["hedge_on"])
        tmf_weight.append(target["TMF"])
        for code in SLEEVE_ORDER:
            sleeve_w[code].append(target[code])
        denom = 1.0 + gross_ret
        held = {
            code: (
                target[code] * (1.0 + simple[code][index]) / denom if denom > 0 else 0.0
            )
            for code in SLEEVE_ORDER
        }
        held_hedge = short * (1.0 + hedge_ret) / denom if denom > 0 else 0.0
    months = len(order)
    return {
        "start": ends[look - 1],
        "end": ends[-1],
        "ends": ends[look:],
        "order": order,
        "order_net": order_net,
        "mix": mix,
        "bench": bench,
        "exante_vol": sum(exante) / months,
        "turnover_yr": turnover / months * 12.0,
        "hedge_share": sum(1 for on in hedge_on if on) / float(months),
        "tmf_avg": sum(tmf_weight) / months,
        "market_hedge_share": sum(1 for w in hedge_w if w < 0) / float(months),
        "market_hedge_avg": sum(hedge_w) / months,
        "trend_exit_avg": exit_count / float(months),
        "rate_block_share": rate_block_count / float(months),
        "gross_avg": sum(gross_w) / months,
        "weight_avg": {code: sum(v) / months for code, v in sleeve_w.items()},
        "look": look,
    }
