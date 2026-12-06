"""금리 추세 조건(2026-12-06~): 미국 10년물 금리가 직전 완료 월까지 12개월 동안 +0.25%p 이상 올랐으면
TMF 위험 예산을 0으로 둔다(금리 급등기에 장기채 3배가 크게 빠지는 것을 막는다).

폭락장에서는 금리가 내려 조건이 꺼지므로 TMF 의 위기 헤지 역할은 그대로 남는다.
2003-10~2026-11 검증(지수 대용): 샤프 0.98→0.98, 최대낙폭 −13.6%→−11.0%, 2022년 −11.2%→−6.3%.
사이트 이력: 샤프 1.26→1.27, 최대낙폭 −12.2%→−11.5%, 2022년 −9.8%→−4.0%.
기간 3·6·12개월 × 기준 0~0.5%p 중 12개월이 기준값에 가장 덜 민감했다. 자료는 야후 ^TNX 월봉(월말 수익률, %).
"""
from __future__ import annotations

import json
import os
import time
from typing import Any, Dict, List, Optional

from pipeline.config import RATE_GATE_LOOKBACK, RATE_GATE_RISE, RATE_GATE_YAHOO
from pipeline.market_hedge import _fetch, _shift

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CACHE = os.path.join(ROOT, "data", "rates_monthly.json")


def load_rates(offline: bool = False, max_age_hours: float = 20.0) -> Optional[Dict[str, Any]]:
    """{"symbol", "levels": {YYYY-MM: 월말 10년물 금리(%)}}. 하루 한 번 받고, 실패하면 캐시."""
    cached = None
    if os.path.exists(CACHE):
        with open(CACHE, "r", encoding="utf-8") as handle:
            cached = json.load(handle)
        age = time.time() - float(cached.get("fetched_ts") or 0)
        if offline or (cached.get("symbol") == RATE_GATE_YAHOO and age < max_age_hours * 3600):
            return cached
    if offline:
        return cached
    try:
        levels = _fetch(RATE_GATE_YAHOO)
    except Exception as exc:  # 네트워크 실패: 캐시로 계속
        print("10년물 금리 월봉 다운로드 실패, 캐시 사용:", repr(exc)[:160])
        return cached
    payload = {"symbol": RATE_GATE_YAHOO, "fetched_ts": time.time(), "levels": levels}
    tmp = CACHE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as handle:
        json.dump(payload, handle)
    os.replace(tmp, CACHE)
    return payload


def _rise(levels: Dict[str, float], last: str, months: int) -> Optional[float]:
    prev = _shift(last, months)
    if last not in levels or prev not in levels:
        return None
    return float(levels[last]) - float(levels[prev])


def rate_gate(
    data: Optional[Dict[str, Any]],
    asof: str,
    months: int = RATE_GATE_LOOKBACK,
    rise: float = RATE_GATE_RISE,
) -> Dict[str, Any]:
    """오늘(asof) 기준 직전 완료 월까지 months 개월 금리 변화. block 이면 TMF 예산 0."""
    levels = (data or {}).get("levels") or {}
    last = _shift(asof[:7], 1)
    change = _rise(levels, last, months) if months > 0 else None
    return {
        "month": last,
        "lookback": months,
        "threshold": rise,
        "level": levels.get(last),
        "change": change,
        "block": bool(months > 0 and change is not None and change >= rise),
    }


def blocks_at(
    data: Optional[Dict[str, Any]],
    ends: List[str],
    months: int = RATE_GATE_LOOKBACK,
    rise: float = RATE_GATE_RISE,
) -> Optional[List[bool]]:
    """backtest 용: index 달 수익을 받기 전(ends[index-1] 월말까지)에 TMF 를 막는가."""
    levels = (data or {}).get("levels") or {}
    if not levels or months <= 0:
        return None
    out: List[bool] = []
    for index in range(len(ends)):
        if index == 0:
            out.append(False)
            continue
        change = _rise(levels, ends[index - 1][:7], months)
        out.append(bool(change is not None and change >= rise))
    return out
