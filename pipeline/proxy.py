"""지수 대용 검증. 현재 구성종목으로 거꾸로 만든 바스켓은 살아남은 종목만 담아(생존편향)
과거 성과가 부풀려진다. 같은 규칙을 실제로 존재했던 지수에 돌려 비교한다.

DRAM → 필라델피아 반도체(^SOX), ARTY → 나스닥100(^NDX), XBI → 나스닥 바이오(^NBI).
세 지수는 가격지수라 배당이 빠져 있다. TMF 는 금리로 재구성한 경로라 생존편향이 없어 그대로 쓴다.
"""
from __future__ import annotations

import json
import os
import time
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from pipeline.config import HEDGE_SLEEVE, SLEEVE_ORDER

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CACHE = os.path.join(ROOT, "data", "proxy_monthly.json")

# XLE 는 야후에 S&P 에너지 지수가 없어 실제 ETF 수정주가(1999-01~)를 쓴다. 실제 펀드라 생존편향이 없다.
PROXY = {"DRAM": "^SOX", "ARTY": "^NDX", "XBI": "^NBI", "XLE": "XLE", "XLP": "XLP"}
PROXY_NAME = {"DRAM": "반도체(^SOX)", "ARTY": "나스닥100(^NDX)", "XBI": "나스닥 바이오(^NBI)", "XLE": "에너지 ETF(XLE)", "XLP": "필수소비재 ETF(XLP)"}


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
    quote = (result.get("indicators") or {}).get("adjclose") or [{}]
    closes = quote[0].get("adjclose") or (result["indicators"]["quote"][0].get("close"))
    out: Dict[str, float] = {}
    for stamp, close in zip(stamps, closes):
        if close is None or close <= 0:
            continue
        month = datetime.fromtimestamp(stamp, timezone.utc).strftime("%Y-%m")
        out[month] = float(close)  # 같은 달이 두 번 오면(진행 중인 달) 뒤 값
    return out


def load_proxy(
    offline: bool = False, max_age_hours: float = 20.0
) -> Optional[Dict[str, Any]]:
    """월말 지수 수준. 하루에 한 번만 받고, 실패하면 캐시를 쓴다."""
    cached = None
    if os.path.exists(CACHE):
        with open(CACHE, "r", encoding="utf-8") as handle:
            cached = json.load(handle)
        age = time.time() - float(cached.get("fetched_ts") or 0)
        same = (cached.get("symbols") or {}) == PROXY
        if offline or (same and age < max_age_hours * 3600):
            return cached
    if offline:
        return cached
    try:
        levels = {code: _fetch(symbol) for code, symbol in PROXY.items()}
    except Exception as exc:  # 네트워크 실패: 캐시로 계속
        print("지수 대용 다운로드 실패, 캐시 사용:", repr(exc)[:160])
        return cached
    payload = {"fetched_ts": time.time(), "symbols": PROXY, "levels": levels}
    tmp = CACHE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as handle:
        json.dump(payload, handle, ensure_ascii=False)
    os.replace(tmp, CACHE)
    return payload


def proxy_sleeves(
    proxy: Optional[Dict[str, Any]], sleeves: Dict[str, Dict[str, Any]]
) -> Optional[Dict[str, Dict[str, Any]]]:
    """risk.monthly_returns 가 읽는 형태(history_basket)로 맞춘다."""
    if not proxy or not proxy.get("levels"):
        return None
    out: Dict[str, Dict[str, Any]] = {}
    for code in SLEEVE_ORDER:
        if code == HEDGE_SLEEVE or code not in PROXY:
            # TMF 는 금리로 복원한 값, XAU·BTC 는 가격 그 자체라 구성종목 생존편향이 없다 — 사이트 이력을 그대로 쓴다.
            out[code] = {
                "history_basket": (sleeves.get(code) or {}).get("history_basket") or []
            }
            continue
        levels = proxy["levels"].get(code) or {}
        if not levels:
            return None
        out[code] = {
            "history_basket": [
                {"d": month + "-28", "v": value}
                for month, value in sorted(levels.items())
            ]
        }
    return out


def align(
    months: List[str], proxy_months: List[str], wealth: List[float]
) -> List[Optional[float]]:
    """대용 경로를 본 검증 달력에 맞추고, 겹치는 첫 달을 1로 다시 맞춘다."""
    lookup = dict(zip(proxy_months, wealth))
    first = next((lookup[m] for m in months if m in lookup), None)
    if not first:
        return [None] * len(months)
    return [round(lookup[m] / first, 4) if m in lookup else None for m in months]
