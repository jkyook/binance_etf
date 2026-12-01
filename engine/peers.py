"""실계좌 운용개시부터 대형 ETF 3종과 성과를 나란히 본다.

비교 상품:
- SPY / QQQ: 바이낸스 TradFi 무기한(SPYUSDT·QQQUSDT) 1시간봉 — 주말·야간도 연속
- AOR: Yahoo 1시간봉 + 비어 있는 구간은 SPYUSDT 수익률로 메움(성장배분≈주식 민감)

실계좌 history 시각(KST)에 직전 봉을 맞춰 같은 기준금액으로 누적한다.
"""
from __future__ import annotations

import json
import os
import time
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Tuple

from pipeline.config import KST

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CACHE = os.path.join(ROOT, "data", "peers_hourly.json")
FAPI = "https://fapi.binance.com"

PEERS = (
    {
        "code": "SPY",
        "name": "S&P500 ETF",
        "note": "미국 대형주 대표 · 바이낸스 SPYUSDT 1시간봉(24시간)",
        "color": "#4f46e5",
        "binance": "SPYUSDT",
        "yahoo": "SPY",
    },
    {
        "code": "QQQ",
        "name": "나스닥100 ETF",
        "note": "기술·성장 대형 · 바이낸스 QQQUSDT 1시간봉(24시간)",
        "color": "#0ea5e9",
        "binance": "QQQUSDT",
        "yahoo": "QQQ",
    },
    {
        "code": "AOR",
        "name": "성장배분 ETF",
        "note": "주식·채권 혼합 · Yahoo 1시간봉, 공백은 SPYUSDT로 메움",
        "color": "#a855f7",
        "binance": None,
        "yahoo": "AOR",
        "fill_with": "SPY",
    },
)


def _parse_start_ms(start: str) -> int:
    text = (start or "").replace("T", " ")[:16]
    try:
        dt = datetime.strptime(text, "%Y-%m-%d %H:%M").replace(tzinfo=KST)
    except ValueError:
        try:
            dt = datetime.strptime(text[:10], "%Y-%m-%d").replace(tzinfo=KST)
        except ValueError:
            dt = datetime.now(KST)
    return int((dt - timedelta(days=3)).timestamp() * 1000)


def _fmt_kst_ms(ms: int) -> str:
    return datetime.fromtimestamp(ms / 1000.0, KST).strftime("%Y-%m-%d %H:%M")


def _fmt_kst_sec(stamp: int) -> str:
    return datetime.fromtimestamp(stamp, KST).strftime("%Y-%m-%d %H:%M")


def _norm_ts(text: str) -> str:
    raw = (text or "").replace("T", " ")
    return raw[:16] if len(raw) >= 16 else (raw[:10] + " 00:00")


def _merge_bars(rows: List[Tuple[str, float]]) -> List[Tuple[str, float]]:
    merged: Dict[str, float] = {}
    for when, price in rows:
        if price and price > 0:
            merged[when] = float(price)
    return sorted(merged.items())


def _fetch_binance_hourly(symbol: str, start_ms: int) -> List[Tuple[str, float]]:
    """바이낸스 USD-M 1시간 봉. 한 번에 최대 1000개."""
    out: List[Tuple[str, float]] = []
    cursor = start_ms
    end_ms = int(time.time() * 1000) + 3600_000
    while cursor < end_ms:
        url = (
            "%s/fapi/v1/klines?symbol=%s&interval=1h&startTime=%d&endTime=%d&limit=1000"
            % (FAPI, urllib.parse.quote(symbol), cursor, end_ms)
        )
        req = urllib.request.Request(url, headers={"User-Agent": "dream-etf/1.0"})
        with urllib.request.urlopen(req, timeout=30) as res:
            rows = json.load(res)
        if not rows:
            break
        for row in rows:
            out.append((_fmt_kst_ms(int(row[0])), float(row[4])))
        last_open = int(rows[-1][0])
        nxt = last_open + 3600_000
        if nxt <= cursor:
            break
        cursor = nxt
        if len(rows) < 1000:
            break
    return _merge_bars(out)


def _fetch_yahoo_hourly(symbol: str, period1_sec: int) -> List[Tuple[str, float]]:
    url = (
        "https://query1.finance.yahoo.com/v8/finance/chart/%s"
        "?period1=%d&period2=%d&interval=1h&includePrePost=true"
        % (urllib.parse.quote(symbol), period1_sec, int(time.time()) + 3600)
    )
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=30) as res:
        data = json.load(res)
    result = ((data.get("chart") or {}).get("result") or [None])[0] or {}
    stamps = result.get("timestamp") or []
    closes = ((result.get("indicators") or {}).get("quote") or [{}])[0].get(
        "close"
    ) or []
    out = [
        (_fmt_kst_sec(int(stamp)), float(close))
        for stamp, close in zip(stamps, closes)
        if close is not None and close > 0
    ]
    return _merge_bars(out)


def _price_on_or_before(rows: List[Tuple[str, float]], ts: str) -> Optional[float]:
    pick = None
    for when, price in rows:
        if when <= ts:
            pick = price
        else:
            break
    return pick


def _fill_with_driver(
    sparse: List[Tuple[str, float]],
    driver: List[Tuple[str, float]],
    start_ts: str,
) -> List[Tuple[str, float]]:
    """sparse에 없는 driver 시각을, 직전 sparse 가격 × driver 상대수익으로 채운다."""
    if not driver:
        return sparse
    sparse_map = {when: price for when, price in sparse}
    # 개시 직전 sparse·driver 앵커
    base_sparse = _price_on_or_before(sparse, start_ts)
    base_driver = _price_on_or_before(driver, start_ts)
    if base_sparse is None and sparse:
        base_sparse = sparse[0][1]
    if base_driver is None and driver:
        base_driver = driver[0][1]
    if not base_sparse or not base_driver:
        return sparse

    filled: Dict[str, float] = dict(sparse_map)
    last_sparse_ts = None
    last_sparse_px = base_sparse
    last_driver_at_sparse = base_driver
    # sparse 타임스탬프 순회하며 앵커 갱신
    sparse_times = sorted(sparse_map)
    di = 0
    for st in sparse_times:
        while di < len(driver) and driver[di][0] <= st:
            di += 1
        last_sparse_ts = st
        last_sparse_px = sparse_map[st]
        last_driver_at_sparse = _price_on_or_before(driver, st) or last_driver_at_sparse

    # driver 전체 시각을 돌며 빈 곳 채움
    for when, dpx in driver:
        if when < start_ts and when not in filled:
            # 개시 전은 driver만으로 sparse 스케일
            filled[when] = base_sparse * (dpx / base_driver)
            continue
        if when in filled:
            last_sparse_ts = when
            last_sparse_px = filled[when]
            last_driver_at_sparse = dpx
            continue
        # 직전 관측 sparse 대비 driver 상대 변화
        ref_driver = last_driver_at_sparse or base_driver
        if ref_driver <= 0:
            continue
        filled[when] = last_sparse_px * (dpx / ref_driver)
    return sorted(filled.items())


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
    start: str, offline: bool = False, max_age_hours: float = 1.0
) -> Dict[str, List[Tuple[str, float]]]:
    """심볼별 (KST 시각, 가격) 시간봉."""
    start_ms = _parse_start_ms(start)
    period1_sec = start_ms // 1000
    cached = _load_cache()
    age = time.time() - float(cached.get("fetched_ts") or 0)
    same_start = (cached.get("start") or "")[:10] == (start or "")[:10]
    source = "binance+yahoo_fill"
    if (
        same_start
        and (cached.get("source") or "") == source
        and (offline or age < max_age_hours * 3600)
        and cached.get("levels")
    ):
        return {
            code: [(str(t), float(p)) for t, p in rows]
            for code, rows in (cached.get("levels") or {}).items()
        }
    if offline and cached.get("levels"):
        return {
            code: [(str(t), float(p)) for t, p in rows]
            for code, rows in (cached.get("levels") or {}).items()
        }

    levels: Dict[str, List[Tuple[str, float]]] = {}
    try:
        # 1) 바이낸스 24h 봉
        for row in PEERS:
            sym = row.get("binance")
            if not sym:
                continue
            levels[row["code"]] = _fetch_binance_hourly(sym, start_ms)
        # 2) AOR 등 Yahoo + SPY로 공백 메움
        for row in PEERS:
            code = row["code"]
            if row.get("binance") and levels.get(code):
                continue
            yahoo = row.get("yahoo")
            bars: List[Tuple[str, float]] = []
            if yahoo:
                try:
                    bars = _fetch_yahoo_hourly(yahoo, period1_sec)
                except Exception as exc:
                    print("Yahoo", yahoo, "실패:", repr(exc)[:120])
            fill_code = row.get("fill_with")
            if fill_code and levels.get(fill_code):
                bars = _fill_with_driver(bars, levels[fill_code], _norm_ts(start))
            levels[code] = bars
    except Exception as exc:
        print("peer 시간봉 다운로드 실패, 캐시 사용:", repr(exc)[:160])
        if cached.get("levels"):
            return {
                code: [(str(t), float(p)) for t, p in rows]
                for code, rows in (cached.get("levels") or {}).items()
            }
        return {}

    _save_cache(
        {
            "fetched_ts": time.time(),
            "start": start,
            "source": source,
            "interval": "1h",
            "levels": {code: rows for code, rows in levels.items()},
        }
    )
    return levels


def _anchor_price(rows: List[Tuple[str, float]], start_ts: str) -> Optional[float]:
    before = None
    for when, price in rows:
        if when <= start_ts:
            before = price
        elif before is None:
            return price
    return before


def build_peers(
    start: str,
    base: float,
    history: List[Dict[str, Any]],
    offline: bool = False,
) -> List[Dict[str, Any]]:
    """live history 시각(KST)에 맞춰 기준금액 환산 곡선·누적수익률을 만든다."""
    if not start or base <= 0 or not history:
        return []
    start_ts = _norm_ts(start)
    levels = load_peer_prices(start, offline=offline)
    out: List[Dict[str, Any]] = []
    for meta in PEERS:
        rows = levels.get(meta["code"]) or []
        anchor = _anchor_price(rows, start_ts)
        if not rows or not anchor or anchor <= 0:
            continue
        series = []
        last_px = anchor
        for point in history:
            ts = _norm_ts(str(point.get("t") or ""))
            px = _price_on_or_before(rows, ts)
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
                "symbol": meta.get("binance") or meta.get("yahoo"),
                "name": meta["name"],
                "note": meta["note"],
                "color": meta["color"],
                "interval": "1h",
                "ret": last["ret"],
                "value_usdt": last["value_usdt"],
                "net_usdt": last["net_usdt"],
                "n_bars": len(rows),
                "history": series,
            }
        )
    return out
