"""조건부 시장 헤지: 미국장이 하락 추세일 때만 주식 노출만큼 SPYUSDT 를 숏한다.

신호는 직전에 끝난 달까지의 SPY 수정주가(야후 월봉) 10개월 수익. 진행 중인 달은 쓰지 않아
한 달 동안 켜짐·꺼짐이 바뀌지 않는다. 슬리브가 아니라 위험균등 비중 위에 얹는 숏이다.
"""
from __future__ import annotations

import json
import os
import time
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from pipeline.config import (
    EQUITY_SLEEVES,
    MARKET_HEDGE,
    MARKET_HEDGE_LOOKBACK,
    MARKET_HEDGE_RATIO,
    MARKET_HEDGE_YAHOO,
)

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CACHE = os.path.join(ROOT, "data", "market_hedge_monthly.json")


def _fetch(symbol: str) -> Dict[str, float]:
    url = (
        "https://query1.finance.yahoo.com/v8/finance/chart/%s?period1=0&period2=%d&interval=1mo"
        % (urllib.parse.quote(symbol), int(time.time()))
    )
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=30) as res:
        data = json.load(res)
    result = data["chart"]["result"][0]
    stamps = result.get("timestamp") or []
    adj = ((result.get("indicators") or {}).get("adjclose") or [{}])[0].get("adjclose")
    closes = adj or result["indicators"]["quote"][0].get("close") or []
    out: Dict[str, float] = {}
    for stamp, close in zip(stamps, closes):
        if close is None or close <= 0:
            continue
        # 월봉 시각은 달 첫날 미국 장 시작 전후라 며칠 더해 그 달로 묶는다.
        month = datetime.fromtimestamp(stamp + 3 * 86400, timezone.utc).strftime(
            "%Y-%m"
        )
        out[month] = float(close)
    return out


def load_levels(
    offline: bool = False, max_age_hours: float = 20.0
) -> Optional[Dict[str, Any]]:
    """{"symbol", "levels": {YYYY-MM: 월말 수정주가}}. 하루 한 번 받고, 실패하면 캐시."""
    cached = None
    if os.path.exists(CACHE):
        with open(CACHE, "r", encoding="utf-8") as handle:
            cached = json.load(handle)
        age = time.time() - float(cached.get("fetched_ts") or 0)
        if offline or (
            cached.get("symbol") == MARKET_HEDGE_YAHOO and age < max_age_hours * 3600
        ):
            return cached
    if offline:
        return cached
    try:
        levels = _fetch(MARKET_HEDGE_YAHOO)
    except Exception as exc:  # 네트워크 실패: 캐시로 계속
        print("시장 헤지 SPY 월봉 다운로드 실패, 캐시 사용:", repr(exc)[:160])
        return cached
    payload = {
        "symbol": MARKET_HEDGE_YAHOO,
        "fetched_ts": time.time(),
        "levels": levels,
    }
    tmp = CACHE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as handle:
        json.dump(payload, handle)
    os.replace(tmp, CACHE)
    return payload


def _shift(month: str, back: int) -> str:
    year, mon = int(month[:4]), int(month[5:7])
    index = year * 12 + (mon - 1) - back
    return "%04d-%02d" % (index // 12, index % 12 + 1)


def trailing(
    levels: Dict[str, float], last: str, months: int = MARKET_HEDGE_LOOKBACK
) -> Optional[float]:
    """last 달 말까지 months 개월 수익. 자료가 없으면 None."""
    start = _shift(last, months)
    if last not in levels or start not in levels or levels[start] <= 0:
        return None
    return levels[last] / levels[start] - 1.0


def decide(
    data: Optional[Dict[str, Any]],
    weights: Dict[str, float],
    asof: str,
    ratio: float = MARKET_HEDGE_RATIO,
) -> Dict[str, Any]:
    """오늘(asof, YYYY-MM-DD) 헤지 비중. 직전 완료 월을 기준으로 판단한다."""
    last = _shift(asof[:7], 1)
    levels = (data or {}).get("levels") or {}
    trail = trailing(levels, last)
    equity = sum(max(0.0, float(weights.get(code) or 0.0)) for code in EQUITY_SLEEVES)
    on = trail is not None and trail < 0
    weight = -ratio * equity if on else 0.0
    if trail is None:
        note = "SPY %d개월 수익 자료(%s)가 없어 시장 헤지를 끕니다." % (MARKET_HEDGE_LOOKBACK, last)
    elif on:
        note = (
            "SPY %d개월 수익이 %+.1f%%(%s 말 기준)로 하락 추세라, 주식 4종 비중 합 %.0f%%의 %.0f%%만큼 SPY를 숏합니다."
            % (MARKET_HEDGE_LOOKBACK, trail * 100, last, equity * 100, ratio * 100)
        )
    else:
        note = (
            "SPY %d개월 수익이 %+.1f%%(%s 말 기준)로 상승 추세라 시장 헤지는 꺼져 있습니다. 음수가 되면 주식 4종 비중만큼 SPY를 숏합니다."
            % (MARKET_HEDGE_LOOKBACK, trail * 100, last)
        )
    return {
        "code": MARKET_HEDGE,
        "symbol": MARKET_HEDGE + "USDT",
        "on": on,
        "trail": trail,
        "month": last,
        "lookback": MARKET_HEDGE_LOOKBACK,
        "ratio": ratio,
        "equity_weight": equity,
        "weight": weight,
        "note": note,
    }


def monthly_returns(
    data: Optional[Dict[str, Any]], ends: List[str]
) -> Optional[List[Optional[float]]]:
    """backtest 용: ends[i] 달의 SPY 월수익(없으면 None)."""
    levels = (data or {}).get("levels") or {}
    if not levels:
        return None
    out: List[Optional[float]] = []
    for month in ends:
        prev = _shift(month, 1)
        if month in levels and prev in levels and levels[prev] > 0:
            out.append(levels[month] / levels[prev] - 1.0)
        else:
            out.append(None)
    return out
