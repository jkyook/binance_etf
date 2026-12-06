"""추세 이탈(2026-12-06~): 직전에 끝난 달까지 10개월 수익이 마이너스인 슬리브는 비중을 0(현금)으로 둔다.

비운 비중은 다른 슬리브에 다시 나누지 않는다(재분배하면 남은 1~2개에 몰려 낙폭이 커졌다).
숏으로 뒤집지도 않는다(반등장 손실이 커서 검증에서 수익이 절반으로 줄었다).
시장 헤지(SPY 숏)는 이렇게 남은 주식 비중 합만큼 건다.
2003-10~2026-11 지수 대용 검증: 연 11.2%→8.3%, 샤프 1.01→0.92, 최대낙폭 −23.5%→−13.4%, 2022년 −22.6%→−10.1%.
"""
from __future__ import annotations

from typing import Any, Dict, List, Optional

from pipeline.config import SLEEVE_ORDER, TREND_EXIT_LOOKBACK
from pipeline.market_hedge import _shift, trailing
from pipeline.risk import available, month_levels


def sleeve_trail(
    sleeve: Dict[str, Any], asof: str, months: int = TREND_EXIT_LOOKBACK
) -> Dict[str, Any]:
    """오늘(asof) 기준 직전 완료 월까지 months 개월 수익. 진행 중인 달은 쓰지 않는다."""
    last = _shift(asof[:7], 1)
    trail = trailing(month_levels(sleeve or {}), last, months)
    return {
        "trail": trail,
        "month": last,
        "lookback": months,
        "exit": bool(months > 0 and trail is not None and trail < 0),
    }


def exits_at(
    simple: Dict[str, List[float]],
    index: int,
    avail: Optional[Dict[str, int]] = None,
    months: int = TREND_EXIT_LOOKBACK,
) -> List[str]:
    """backtest 용: index 달 수익을 받기 전에 비울 슬리브. 직전 months 개월 자료가 다 있어야 판단한다."""
    if months <= 0 or index - months < 0:
        return []
    out = []
    for code in SLEEVE_ORDER:
        if not available(avail, code, index - months):
            continue
        level = 1.0
        for value in simple[code][index - months : index]:
            level *= 1.0 + value
        if level - 1.0 < 0:
            out.append(code)
    return out
