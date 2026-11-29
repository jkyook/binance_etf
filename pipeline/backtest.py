"""규칙 검증: 매달 과거 36개월만 보고 비중을 다시 정한 뒤 다음 달 수익을 받는다.

사이트 전망은 과거 기록이 없어 넣지 않는다. 검증하는 것은 위험균등·TMF 조건·한도·비용이다.
펀딩은 오늘 추정치를 과거 전 기간에 적용한 스트레스 값이다.
"""
from __future__ import annotations

from typing import Any, Dict, List, Optional

from pipeline.config import EQUITY_SLEEVES, FEE_ONE_WAY, LOOKBACK_MONTHS, SLEEVE_ORDER
from pipeline.risk import base_allocation, port_vol, scale_weights, window_stats


def walk_forward(
    returns: Dict[str, Any],
    funding: Optional[Dict[str, float]] = None,
    look: int = LOOKBACK_MONTHS,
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
    turnover = 0.0
    for index in range(look, len(ends)):
        stats = window_stats(simple, index, look)
        base = base_allocation(stats["vol"], stats["corr"], stats["hedge_corr"])
        target = scale_weights(base["weights"], stats["vol"], stats["corr"])
        trade = sum(abs(target[code] - held[code]) for code in SLEEVE_ORDER)
        turnover += trade
        fee = trade * FEE_ONE_WAY
        gross_ret = (
            sum(target[code] * simple[code][index] for code in SLEEVE_ORDER) - fee
        )
        cost = sum(target[code] * carry.get(code, 0.0) for code in SLEEVE_ORDER) / 12.0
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
        denom = 1.0 + gross_ret
        held = {
            code: (
                target[code] * (1.0 + simple[code][index]) / denom if denom > 0 else 0.0
            )
            for code in SLEEVE_ORDER
        }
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
        "look": look,
    }
