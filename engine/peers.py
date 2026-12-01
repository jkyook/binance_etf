"""실계좌 운용개시부터 대형 ETF 3종과 성과를 나란히 본다.

비교 상품(유동성 큰 대표 펀드):
- SPY: S&P500 (미국 대형주)
- QQQ: 나스닥100 (기술·성장)
- AOR: iShares Core Growth Allocation (주식·채권 혼합)

가격은 Yahoo 일봉 수정주가. 운용개시일 종가=기준금액으로 맞춰 누적한다.
"""
from __future__ import annotations

import json
import os
import time
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CACHE = os.path.join(ROOT, "data", "peers_daily.json")

PEERS = (
    {
        "code": "SPY",
        "symbol": "SPY",
        "name": "S&P500 ETF",
        "note": "미국 대형주 대표 · 세계 최대급 규모",
        "color": "#4f46e5",
    },
    {
        "code": "QQQ",
        "symbol": "QQQ",
        "name": "나스닥100 ETF",
        "note": "기술·성장 대형 · ARTY·DRAM과 성격이 가깝다",
        "color": "#0ea5e9",
    },
    {
        "code": "AOR",
        "symbol": "AOR",
        "name": "성장배분 ETF",
        "note": "주식·채권 혼합 대규모 배분 펀드",
        "color": "#a855f7",
    },
)


def _parse_start(start: str) -> int:
    """'YYYY-MM-DD HH:MM' 또는 ISO → UTC 초(여유 7일 앞)."""
    text = (start or "").replace("T", " ")[:16]
    try:
        dt = datetime.strptime(text, "%Y-%m-%d %H:%M").replace(tzinfo=timezone.utc)
    except ValueError:
        try:
            dt = datetime.strptime(text[:10], "%Y-%m-%d").replace(tzinfo=timezone.utc)
        except ValueError:
            dt = datetime.now(timezone.utc)
    return int(dt.timestamp()) - 7 * 86400


def _fetch_daily(symbol: str, period1: int) -> List[Tuple[str, float]]:
    url = (
        "https://query1.finance.yahoo.com/v8/finance/chart/%s"
        "?period1=%d&period2=%d&interval=1d"
        % (urllib.parse.quote(symbol), period1, int(time.time()) + 86400)
    )
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=30) as res:
        data = json.load(res)
    result = (data.get("chart") or {}).get("result") or [None]
    result = result[0] or {}
    stamps = result.get("timestamp") or []
    quote = ((result.get("indicators") or {}).get("adjclose") or [{}])[0]
    closes = quote.get("adjclose")
    if not closes:
        closes = ((result.get("indicators") or {}).get("quote") or [{}])[0].get("close")
    out: List[Tuple[str, float]] = []
    for stamp, close in zip(stamps, closes or []):
        if close is None or close <= 0:
            continue
        day = datetime.fromtimestamp(stamp, timezone.utc).strftime("%Y-%m-%d")
        out.append((day, float(close)))
    return out


def _load_cache() -> Dict[str, Any]:
    if not os.path.exists(CACHE):
        return {}
    with open(CACHE, "r", encoding="utf-8") as handle:
        return json.load(handle)


def _save_cache(payload: Dict[str, Any]) -> None:
    os.makedirs(os.path.dirname(CACHE), exist_ok=True)
    tmp = CACHE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as handle:
        json.dump(payload, handle, ensure_ascii=False)
    os.replace(tmp, CACHE)


def load_peer_prices(
    start: str, offline: bool = False, max_age_hours: float = 6.0
) -> Dict[str, List[Tuple[str, float]]]:
    """심볼별 (날짜, 수정주가) 목록. 캐시 우선."""
    period1 = _parse_start(start)
    cached = _load_cache()
    age = time.time() - float(cached.get("fetched_ts") or 0)
    same_start = (cached.get("start") or "")[:10] == (start or "")[:10]
    symbols = {row["code"]: row["symbol"] for row in PEERS}
    if (
        same_start
        and (cached.get("symbols") or {}) == symbols
        and (offline or age < max_age_hours * 3600)
        and cached.get("levels")
    ):
        return {
            code: [(d, float(p)) for d, p in rows]
            for code, rows in (cached.get("levels") or {}).items()
        }
    if offline and cached.get("levels"):
        return {
            code: [(d, float(p)) for d, p in rows]
            for code, rows in (cached.get("levels") or {}).items()
        }
    levels: Dict[str, List[Tuple[str, float]]] = {}
    try:
        for row in PEERS:
            levels[row["code"]] = _fetch_daily(row["symbol"], period1)
    except Exception as exc:
        print("peer ETF 다운로드 실패, 캐시 사용:", repr(exc)[:160])
        if cached.get("levels"):
            return {
                code: [(d, float(p)) for d, p in rows]
                for code, rows in (cached.get("levels") or {}).items()
            }
        return {}
    _save_cache(
        {
            "fetched_ts": time.time(),
            "start": start,
            "symbols": symbols,
            "levels": {code: rows for code, rows in levels.items()},
        }
    )
    return levels


def _day(text: str) -> str:
    return (text or "")[:10]


def _anchor_price(rows: List[Tuple[str, float]], start_day: str) -> Optional[float]:
    """운용개시 직전(또는 당일) 종가. 없으면 개시 이후 첫 종가."""
    before = None
    for day, price in rows:
        if day <= start_day:
            before = price
        elif before is None:
            return price
    return before


def _price_on_or_before(rows: List[Tuple[str, float]], day: str) -> Optional[float]:
    pick = None
    for d, price in rows:
        if d <= day:
            pick = price
        else:
            break
    return pick


def build_peers(
    start: str,
    base: float,
    history: List[Dict[str, Any]],
    offline: bool = False,
) -> List[Dict[str, Any]]:
    """live history 시각에 맞춰 기준금액 환산 곡선·누적수익률을 만든다."""
    if not start or base <= 0 or not history:
        return []
    start_day = _day(start)
    levels = load_peer_prices(start, offline=offline)
    out: List[Dict[str, Any]] = []
    for meta in PEERS:
        rows = levels.get(meta["code"]) or []
        anchor = _anchor_price(rows, start_day)
        if not rows or not anchor or anchor <= 0:
            continue
        series = []
        last_px = anchor
        for point in history:
            day = _day(point.get("t") or "")
            px = _price_on_or_before(rows, day)
            if px is None:
                px = last_px
            else:
                last_px = px
            ret = px / anchor - 1.0
            series.append(
                {
                    "t": point.get("t"),
                    "ret": ret,
                    "value_usdt": round(base * (1.0 + ret), 4),
                    "net_usdt": round(base * ret, 4),
                }
            )
        if not series:
            continue
        # 개시 시점 값을 기준금액으로 맞춰 곡선이 같은 점에서 출발하게 한다.
        start_ret = series[0]["ret"]
        for row in series:
            adj = row["ret"] - start_ret
            row["ret"] = adj
            row["value_usdt"] = round(base * (1.0 + adj), 4)
            row["net_usdt"] = round(base * adj, 4)
        last = series[-1]
        out.append(
            {
                "code": meta["code"],
                "symbol": meta["symbol"],
                "name": meta["name"],
                "note": meta["note"],
                "color": meta["color"],
                "ret": last["ret"],
                "value_usdt": last["value_usdt"],
                "net_usdt": last["net_usdt"],
                "history": series,
            }
        )
    return out
