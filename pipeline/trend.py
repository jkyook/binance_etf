"""추세 이탈(2026-12-06~): 직전에 끝난 달까지 10개월 수익이 마이너스인 슬리브는 비중을 0(현금)으로 둔다.

비운 비중은 다른 슬리브에 다시 나누지 않는다(재분배하면 남은 1~2개에 몰려 낙폭이 커졌다).
숏으로 뒤집지도 않는다(반등장 손실이 커서 검증에서 수익이 절반으로 줄었다).
시장 헤지(SPY 숏)는 이렇게 남은 주식 비중 합만큼 건다.
2003-10~2026-11 지수 대용 검증: 연 11.2%→8.3%, 샤프 1.01→0.92, 최대낙폭 −23.5%→−13.4%, 2022년 −22.6%→−10.1%.

깊은 하락 뒤 조기 재진입(2026-12-06~ 켬, TREND_REENTRY_DEPTH=0.20): 주식 슬리브의 10개월 수익이 −TREND_REENTRY_DEPTH 이하로 깊게
빠졌는데 직전 TREND_REENTRY_FAST 개월 수익이 플러스면 이탈을 풀어 다시 담는다(공포 바닥 반등을 덜 놓치려고).
VIX·SPY 낙폭 같은 시장 공포 지표는 폭락 초입(2008-09, 2020-02)에도 켜져 쓰지 않는다.
"""
from __future__ import annotations

from typing import Any, Dict, List, Optional

from pipeline.config import (
    EQUITY_SLEEVES,
    SLEEVE_ORDER,
    TREND_EXIT_LOOKBACK,
    TREND_REENTRY_DEPTH,
    TREND_REENTRY_FAST,
)
from pipeline.market_hedge import _shift, trailing
from pipeline.risk import available, month_levels


def _reenter(code: Optional[str], trail: Optional[float], fast: Optional[float], depth: float) -> bool:
    return bool(
        depth > 0
        and code in EQUITY_SLEEVES
        and trail is not None
        and trail <= -depth
        and fast is not None
        and fast > 0
    )


def sleeve_trail(
    sleeve: Dict[str, Any],
    asof: str,
    months: int = TREND_EXIT_LOOKBACK,
    code: Optional[str] = None,
    depth: Optional[float] = None,
    fast_months: int = TREND_REENTRY_FAST,
) -> Dict[str, Any]:
    """오늘(asof) 기준 직전 완료 월까지 months 개월 수익. 진행 중인 달은 쓰지 않는다."""
    depth = TREND_REENTRY_DEPTH if depth is None else depth
    last = _shift(asof[:7], 1)
    levels = month_levels(sleeve or {})
    trail = trailing(levels, last, months)
    fast = trailing(levels, last, fast_months) if fast_months > 0 else None
    down = bool(months > 0 and trail is not None and trail < 0)
    reentry = down and _reenter(code, trail, fast, depth)
    return {
        "trail": trail,
        "month": last,
        "lookback": months,
        "fast": fast,
        "fast_lookback": fast_months,
        "reentry": reentry,
        "exit": down and not reentry,
    }


def _cum(values: List[float]) -> float:
    level = 1.0
    for value in values:
        level *= 1.0 + value
    return level - 1.0


def exits_at(
    simple: Dict[str, List[float]],
    index: int,
    avail: Optional[Dict[str, int]] = None,
    months: int = TREND_EXIT_LOOKBACK,
    depth: Optional[float] = None,
    fast_months: int = TREND_REENTRY_FAST,
) -> List[str]:
    """backtest 용: index 달 수익을 받기 전에 비울 슬리브. 직전 months 개월 자료가 다 있어야 판단한다."""
    depth = TREND_REENTRY_DEPTH if depth is None else depth
    if months <= 0 or index - months < 0:
        return []
    out = []
    for code in SLEEVE_ORDER:
        if not available(avail, code, index - months):
            continue
        trail = _cum(simple[code][index - months : index])
        if trail >= 0:
            continue
        fast = _cum(simple[code][index - fast_months : index]) if 0 < fast_months <= index else None
        if _reenter(code, trail, fast, depth):
            continue
        out.append(code)
    return out
