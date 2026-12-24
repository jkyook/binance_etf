"""dream-etf 목표 비중을 바이낸스 USD-M 계정에 맞춘다.

기본은 종이 주문입니다. 실주문은 아래 세 가지가 모두 있을 때만 나갑니다.

    ETF_MODE=live
    ETF_LIVE_CONFIRM=YES
    --live

대상 심볼은 DRAMUSDT, ARTYUSDT, XBIUSDT, XLEUSDT, XAUUSDT, BTCUSDT, TMFUSDT, XLP 대용 KOUSDT·WMTUSDT·COSTUSDT 와 시장 헤지 SPYUSDT 뿐입니다
(XLE 는 2026-12-01, XAU 는 2026-12-03, BTC 는 2026-12-06, XLP 대용은 2026-12-24 편입).
다른 포지션은 읽지도, 닫지도 않습니다.

멈춤: 저장소 루트에 HALT 파일을 두거나 ETF_HALT=1 이면 주문하지 않고 기록만 남긴다.
기록: state/live/DATE.json(비공개, 커밋 안 함), 공개 요약은 비중(%)만 latest.json 의 live 에 넣는다.
"""
from __future__ import annotations

import argparse
import hashlib
import hmac
import json
import math
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime
from typing import Any, Dict, List, Optional

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from pipeline.config import (  # noqa: E402
    GROSS_CAP,
    KST,
    LIMIT_SLIP,
    LIVE_LEVERAGE,
    SIZING_FLOOR_USDT,
    SIZING_USDT,
    LIQUIDITY_FRAC,
    MAX_BASIS,
    MAX_SPREAD_BP,
    MAX_WEIGHT,
    REBALANCE_BAND,
    EQUITY_SLEEVES,
    MARKET_HEDGE,
    MARKET_HEDGE_RATIO,
    SLEEVE_LEGS,
    SLEEVE_ORDER,
    TRADE_ORDER,
    TRADE_SYMBOLS,
    legs_of,
)

FAPI = "https://fapi.binance.com"
BOOK_PATH = os.path.join(ROOT, "site", "data", "latest.json")
SNAPSHOT_DIR = os.path.join(ROOT, "data", "snapshots")
LIVE_DIR = os.path.join(ROOT, "state", "live")
LIVE_PUBLIC = os.path.join(ROOT, "state", "live_public.json")
HALT_PATH = os.path.join(ROOT, "HALT")
# 심볼 → 계약 이름(KOUSDT → KO). 슬리브 코드는 config.LEG_PARENT 로 찾는다.
ALLOW = {symbol: symbol[:-4] for symbol in TRADE_SYMBOLS}


def _env(name: str) -> str:
    raw = (os.environ.get(name) or "").strip()
    if len(raw) >= 2 and raw[0] == raw[-1] and raw[0] in ("'", '"'):
        raw = raw[1:-1]
    return raw


def _write(path: str, payload: Dict[str, Any]) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as handle:
        json.dump(payload, handle, ensure_ascii=False, indent=2)
        handle.write("\n")
    os.replace(tmp, path)


def load_book(path: str) -> Dict[str, Any]:
    if not os.path.exists(path):
        raise SystemExit("목표 비중이 없습니다. 먼저 python pipeline/run_daily.py 를 실행하세요.")
    with open(path, "r", encoding="utf-8") as handle:
        return json.load(handle)


def check_book(book: Dict[str, Any], today: str) -> List[str]:
    """주문 전에 장부가 오늘 것이고 한도를 지키는지 본다. 문제 목록을 돌려준다."""
    problems = []
    asof = (book.get("meta") or {}).get("asof")
    if asof != today:
        problems.append("장부 날짜 %s가 오늘 %s와 다릅니다." % (asof, today))
    weights = book.get("weights") or {}
    gross = 0.0
    hedge = float(weights.get(MARKET_HEDGE) or 0)
    equity_w = sum(max(0.0, float(weights.get(code) or 0)) for code in EQUITY_SLEEVES)
    if hedge > 1e-9:
        problems.append("시장 헤지 %s 비중이 양수입니다(숏만 허용)." % MARKET_HEDGE)
    if -hedge > MARKET_HEDGE_RATIO * equity_w + 1e-6:
        problems.append(
            "시장 헤지 숏 %.1f%%가 주식 비중 합 %.1f%% × %.1f를 넘습니다."
            % (-hedge * 100, equity_w * 100, MARKET_HEDGE_RATIO)
        )
    for code in SLEEVE_ORDER:
        value = float(weights.get(code) or 0)
        if value < 0:
            problems.append("%s 비중이 음수입니다(숏 금지)." % code)
        if value > MAX_WEIGHT + 1e-9:
            problems.append("%s 비중 %.1f%%가 종목 한도를 넘습니다." % (code, value * 100))
        gross += abs(value)
    if gross > GROSS_CAP + 1e-9:
        problems.append("총노출 %.1f%%가 한도를 넘습니다." % (gross * 100))
    return problems


def halted() -> Optional[str]:
    if os.path.exists(HALT_PATH):
        return "HALT 파일이 있어 주문을 멈췄습니다."
    if _env("ETF_HALT") == "1":
        return "ETF_HALT=1 이라 주문을 멈췄습니다."
    return None


def public_get(path: str) -> Any:
    request = urllib.request.Request(
        FAPI + path, headers={"User-Agent": "dream-etf/1.0"}
    )
    with urllib.request.urlopen(request, timeout=20) as response:
        return json.loads(response.read().decode("utf-8"))


def load_filters() -> Dict[str, Dict[str, float]]:
    info = public_get("/fapi/v1/exchangeInfo")
    found: Dict[str, Dict[str, float]] = {}
    for row in info.get("symbols") or []:
        symbol = row.get("symbol")
        if symbol not in ALLOW:
            continue
        spec = {"step": 0.01, "min_qty": 0.01, "tick": 0.01, "min_notional": 5.0}
        for item in row.get("filters") or []:
            kind = item.get("filterType")
            if kind == "LOT_SIZE":
                spec["step"] = float(item.get("stepSize") or 0.01)
                spec["min_qty"] = float(item.get("minQty") or 0.01)
            elif kind == "PRICE_FILTER":
                spec["tick"] = float(item.get("tickSize") or 0.01)
            elif kind == "MIN_NOTIONAL":
                spec["min_notional"] = float(item.get("notional") or 5)
        found[symbol] = spec
    missing = [symbol for symbol in ALLOW if symbol not in found]
    if missing:
        raise SystemExit("거래소에 계약이 없습니다: %s" % ", ".join(missing))
    return found


def load_market() -> Dict[str, Dict[str, float]]:
    out = {}
    for symbol in ALLOW:
        premium = public_get("/fapi/v1/premiumIndex?symbol=" + symbol)
        top = public_get("/fapi/v1/ticker/bookTicker?symbol=" + symbol)
        ticker = public_get("/fapi/v1/ticker/24hr?symbol=" + symbol)
        out[symbol] = {
            "mark": float(premium.get("markPrice") or 0),
            "index": float(premium.get("indexPrice") or 0),
            "bid": float(top.get("bidPrice") or 0),
            "ask": float(top.get("askPrice") or 0),
            "quote_volume": float(ticker.get("quoteVolume") or 0),
        }
    return out


def nearest_step(qty: float, step: float) -> float:
    """가장 가까운 수량 단위. BTCUSDT 처럼 한 단위(0.001 BTC)가 지갑의 몇 %나 되는 상품에서
    내림만 하면 목표가 계속 한 단위 모자라거나 최소 주문 금액 밑으로 떨어진다."""
    if step <= 0:
        return qty
    units = math.floor((qty / step) + 0.5 + 1e-9)
    return round(units * step, 8)


def floor_step(qty: float, step: float) -> float:
    if step <= 0:
        return qty
    units = math.floor((qty / step) + 1e-9)
    return round(units * step, 8)


def limit_price(mark: float, side: str, tick: float, slip: float = LIMIT_SLIP) -> str:
    raw = mark * (1.0 + slip) if side == "BUY" else mark * (1.0 - slip)
    if tick <= 0:
        return "%.8f" % raw
    units = (
        math.ceil(raw / tick - 1e-9) if side == "BUY" else math.floor(raw / tick + 1e-9)
    )
    price = max(tick, units * tick)
    decimals = max(0, int(round(-math.log10(tick)))) if tick < 1 else 0
    return "%.*f" % (decimals, price)


class Binance:
    def __init__(self, key: str, secret: str) -> None:
        self.key = key
        self.secret = secret.encode("utf-8")

    def request(
        self, method: str, path: str, params: Optional[Dict[str, Any]] = None
    ) -> Any:
        query = dict(params or {})
        query["timestamp"] = int(time.time() * 1000)
        query["recvWindow"] = 5000
        payload = urllib.parse.urlencode(query)
        signature = hmac.new(
            self.secret, payload.encode("utf-8"), hashlib.sha256
        ).hexdigest()
        url = FAPI + path + "?" + payload + "&signature=" + signature
        request = urllib.request.Request(
            url,
            data=b"" if method == "POST" else None,
            method=method,
            headers={"X-MBX-APIKEY": self.key, "User-Agent": "dream-etf/1.0"},
        )
        try:
            with urllib.request.urlopen(request, timeout=20) as response:
                body = response.read().decode("utf-8")
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", errors="replace")
            raise SystemExit(
                "바이낸스 %s %s → %s %s" % (method, path, exc.code, detail[:300])
            )
        return json.loads(body) if body else {}


def _skip(
    symbol: str, reason: str, current: float, target: float, code: str = ""
) -> Dict[str, Any]:
    return {
        "symbol": symbol,
        "action": "skip",
        "reason": reason,
        "reason_code": code,
        "current_qty": current,
        "target_qty": target,
    }


def target_orders(
    book: Dict[str, Any],
    equity: float,
    positions: Dict[str, float],
    max_order: float,
    specs: Dict[str, Dict[str, float]],
    market: Optional[Dict[str, Dict[str, float]]] = None,
    band: float = REBALANCE_BAND,
) -> List[Dict[str, Any]]:
    """목표와 보유 차이를 주문으로 바꾼다. 늘리는 주문만 밴드·스프레드·괴리·유동성 검사를 받는다."""
    weights = book.get("weights") or {}
    sleeves = {row["code"]: row for row in book.get("sleeves") or []}
    orders = []
    for code, symbol, share in [
        (code, symbol, share) for code in TRADE_ORDER for symbol, share in legs_of(code)
    ]:
        split = code in SLEEVE_LEGS
        weight = float(weights.get(code) or 0) * share
        # 나눠 담는 슬리브의 카드 가격은 묶음 가격이라 개별 계약에는 쓰지 않는다.
        card = {} if split else sleeves.get(code) or {}
        quote = (market or {}).get(symbol) or {}
        mark = float(quote.get("mark") or card.get("mark") or 0)
        if split and weight == 0 and abs(float(positions.get(symbol) or 0)) < 1e-12:
            orders.append(_skip(symbol, "목표 0, 보유 없음.", 0.0, 0.0, "flat"))
            continue
        if (
            code == MARKET_HEDGE
            and abs(float(weights.get(code) or 0)) < 1e-12
            and abs(float(positions.get(symbol) or 0)) < 1e-12
        ):
            orders.append(_skip(symbol, "시장 헤지 꺼짐, 보유 없음.", 0.0, 0.0, "flat"))
            continue
        if mark <= 0:
            raise SystemExit("%s 마크 가격이 없습니다. 일일 분석을 다시 실행하세요." % symbol)
        spec = specs[symbol]
        current = float(positions.get(symbol) or 0)
        target_notional = equity * weight
        target_qty = target_notional / mark
        if 0 < abs(target_notional) < spec["min_notional"]:
            if abs(current) < 1e-12:
                orders.append(
                    _skip(
                        symbol,
                        "목표 %.2f USDT가 최소 주문 %.0f USDT보다 작습니다(지갑 부족)."
                        % (target_notional, spec["min_notional"]),
                        current,
                        target_qty,
                        "min_notional",
                    )
                )
                continue
            target_qty = 0.0
        if abs(target_qty) < 1e-12 and abs(current) < 1e-12:
            orders.append(_skip(symbol, "목표 0, 보유 없음.", current, target_qty, "flat"))
            continue
        delta = target_qty - current
        closing = abs(target_qty) < 1e-12 and abs(current) > 0
        reducing = closing or (current * delta < 0 and abs(target_qty) < abs(current))
        delta_notional = abs(delta) * mark
        threshold = max(spec["min_notional"], band * equity)
        if not closing and delta_notional < threshold:
            skip = _skip(
                symbol,
                "차이 %.2f USDT가 거래 밴드 %.2f USDT 안입니다." % (delta_notional, threshold),
                current,
                target_qty,
                "band",
            )
            if reducing:
                # 같은 날 늘리는 주문이 있으면 증거금을 비우려고 이 줄이기를 살린다(아래 후처리).
                skip["_reduce"] = {
                    "qty": floor_step(abs(delta), spec["step"]),
                    "min_qty": spec["min_qty"],
                    "side": "BUY" if delta > 0 else "SELL",
                    "price": limit_price(
                        mark, "BUY" if delta > 0 else "SELL", spec["tick"]
                    ),
                    "mark": mark,
                }
            orders.append(skip)
            continue
        bid = float(quote.get("bid") or 0)
        ask = float(quote.get("ask") or 0)
        note = ""
        if not reducing:
            if bid > 0 and ask >= bid:
                spread_bp = (ask - bid) / ((ask + bid) / 2.0) * 1e4
                if spread_bp > MAX_SPREAD_BP:
                    orders.append(
                        _skip(
                            symbol,
                            "호가 스프레드 %.0fbp가 %.0fbp를 넘습니다."
                            % (spread_bp, MAX_SPREAD_BP),
                            current,
                            target_qty,
                            "spread",
                        )
                    )
                    continue
            etf = float((quote.get("index") if split else card.get("etf_price")) or 0)
            if etf > 0 and abs(mark / etf - 1.0) > MAX_BASIS:
                orders.append(
                    _skip(
                        symbol,
                        "마크가 ETF 가격과 %+.1f%% 벌어졌습니다." % ((mark / etf - 1.0) * 100),
                        current,
                        target_qty,
                        "basis",
                    )
                )
                continue
            volume = float(quote.get("quote_volume") or 0)
            if volume > 0 and delta_notional > LIQUIDITY_FRAC * volume:
                delta = math.copysign(LIQUIDITY_FRAC * volume / mark, delta)
                note = "24시간 거래대금의 %.0f%%로 줄였습니다." % (LIQUIDITY_FRAC * 100)
        # 줄이는 주문은 내림(보유보다 더 팔지 않게), 늘리는 주문은 가장 가까운 단위.
        qty = (floor_step if reducing else nearest_step)(abs(delta), spec["step"])
        notional = qty * mark
        if qty < spec["min_qty"] or (notional < spec["min_notional"] and not closing):
            orders.append(
                _skip(
                    symbol,
                    "수량 단위로 맞추면 최소 수량·주문 금액보다 작습니다." + (" " + note if note else ""),
                    current,
                    target_qty,
                    "min_qty",
                )
            )
            continue
        if notional - max_order > 1e-6:
            raise SystemExit(
                "%s 주문 명목 %.0f USDT가 한도 %.0f 를 넘습니다. ETF_MAX_ORDER_USDT 를 확인하세요."
                % (symbol, notional, max_order)
            )
        side = "BUY" if delta > 0 else "SELL"
        orders.append(
            {
                "symbol": symbol,
                "action": "order",
                "side": side,
                "type": "LIMIT",
                "timeInForce": "IOC",
                "quantity": qty,
                "price": limit_price(mark, side, spec["tick"]),
                "mark": mark,
                "reduceOnly": reducing,
                "current_qty": current,
                "target_qty": target_qty,
                "notional": notional,
                "note": note,
            }
        )
    return _fund_new_buys(orders)


def _fund_new_buys(orders: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """늘리는 주문이 있는 날에는 밴드 안이라 건너뛴 줄이기도 낸다(reduce-only 는 최소 주문금액 예외).

    밴드만 보고 줄이기를 미루면, 새로 늘리는 슬리브(예: 2026-12-03 XAU 편입)의 증거금이 비지 않아
    거래소가 'Margin is insufficient' 로 거절한다. 줄이기를 먼저 체결하도록 순서도 앞으로 둔다.
    """
    buying = any(row["action"] == "order" and not row["reduceOnly"] for row in orders)
    out = []
    for row in orders:
        spec = row.pop("_reduce", None)
        if buying and spec and spec["qty"] >= spec["min_qty"]:
            row = {
                "symbol": row["symbol"],
                "action": "order",
                "side": spec["side"],
                "type": "LIMIT",
                "timeInForce": "IOC",
                "quantity": spec["qty"],
                "price": spec["price"],
                "mark": spec["mark"],
                "reduceOnly": True,
                "current_qty": row["current_qty"],
                "target_qty": row["target_qty"],
                "notional": spec["qty"] * spec["mark"],
                "note": "밴드 안이지만 새로 늘리는 주문의 증거금을 비우려고 줄입니다.",
            }
        out.append(row)
    first = [r for r in out if r["action"] == "order" and r["reduceOnly"]]
    rest = [r for r in out if not (r["action"] == "order" and r["reduceOnly"])]
    return first + rest


def min_equity(
    weights: Dict[str, float],
    specs: Dict[str, Dict[str, float]],
    band: float = REBALANCE_BAND,
) -> float:
    """모든 목표 슬리브가 최소 주문 금액을 넘으려면 필요한 지갑 크기."""
    need = 0.0
    for code in TRADE_ORDER:
        weight = abs(float(weights.get(code) or 0))
        for symbol, share in legs_of(code):
            if weight > 0 and symbol in specs:
                need = max(need, specs[symbol]["min_notional"] / (weight * share))
    return need


def usdt_wallet(account: Dict[str, Any]) -> float:
    """운용 기준이 되는 지갑 = 선물 지갑의 USDT 잔고만.

    2026-12-03 Multi-Assets 모드를 켜서 USDC·FDUSD 도 증거금으로 쓰지만, totalWalletBalance 는
    그 자산까지 합쳐 커지므로 운용 규모가 저절로 늘지 않게 USDT 행만 본다(나머지는 증거금 여유).
    """
    for row in account.get("assets") or []:
        if row.get("asset") == "USDT":
            return float(row.get("walletBalance") or 0)
    return float(account.get("totalWalletBalance") or 0)


SIZING_LOG = os.path.join(ROOT, "state", "sizing_log.json")


def log_sizing(base: float, when: Optional[str] = None) -> None:
    """실주문마다 쓴 운용 기준금액을 남긴다. live_report 가 구간별 수익률 분모로 쓴다."""
    stamp = when or datetime.now(KST).strftime("%Y-%m-%d %H:%M")
    rows: List[Dict[str, Any]] = []
    if os.path.exists(SIZING_LOG):
        with open(SIZING_LOG, "r", encoding="utf-8") as handle:
            rows = json.load(handle)
    rows = [row for row in rows if row.get("t") != stamp]
    rows.append({"t": stamp, "base": round(float(base), 4)})
    rows.sort(key=lambda row: row["t"])
    tmp = SIZING_LOG + ".tmp"
    with open(tmp, "w", encoding="utf-8") as handle:
        json.dump(rows, handle, ensure_ascii=False, indent=1)
    os.replace(tmp, SIZING_LOG)


def sizing_base(
    wallet: float, configured: str, leverage: int, gross: Optional[float] = None
) -> float:
    """비중을 곱할 기준금액. 한도까지 다 채워도 증거금이 지갑의 95% 안이어야 한다.

    총노출 한도를 풀어 기준금액이 커져도, 과거 성과 곡선은 그대로 두고 기준금액만
    지갑·레버리지에 맞게 낮춘다(히스토리 start/base 기록은 live_report 가 유지).
    """
    base = max(
        wallet, float(configured) if (configured or "").strip() else SIZING_FLOOR_USDT
    )
    if leverage < 1 or leverage > 5:
        raise SystemExit("레버리지는 1~5배만 허용합니다.")
    # 시장 헤지 숏이 켜지면 롱+숏 명목이 모두 증거금을 쓴다. 오늘 목표 총노출(롱 한도 이상)로 나눈다.
    cap = max(GROSS_CAP, float(gross or 0.0), 1e-9)
    limit = wallet * leverage * 0.95 / cap
    if base > limit + 1e-9:
        print(
            "기준금액 %.0f → %.2f USDT로 조정 (증거금 %.2f × %d배 × 95%% / 총노출 %.0f%%)"
            % (base, limit, wallet, leverage, cap * 100)
        )
        base = limit
    return base


def order_cap(equity: float, live: bool, configured: str) -> float:
    """수동 실행의 기본 한도는 500 USDT. 예약 실주문은 지갑의 30%까지 허용한다.

    장부 검증은 config 의 종목·총노출 한도를 따른다.
    """
    text = (configured or "").strip()
    if text:
        return float(text)
    if live:
        return max(500.0, equity * 0.30)
    return 500.0


def _print_orders(orders: List[Dict[str, Any]], equity: float, live: bool) -> None:
    mode = "실주문" if live else "종이"
    print("%s  equity %.2f USDT" % (mode, equity))
    for order in orders:
        if order["action"] == "skip":
            print("  %s 유지 (%s)" % (order["symbol"], order["reason"]))
            continue
        print(
            "  %s %s %s qty %s @ %s  reduceOnly=%s  ~%.2f USDT %s"
            % (
                order["side"],
                order["symbol"],
                order["type"],
                order["quantity"],
                order["price"],
                order["reduceOnly"],
                order["notional"],
                order.get("note") or "",
            )
        )


PUBLIC_REASON = {
    "min_notional": "목표 금액이 최소 주문 금액(상품별 5~50 USDT)보다 작습니다.",
    "min_qty": "수량 단위로 맞추면 최소 주문보다 작습니다.",
    "band": "목표와 차이가 거래 밴드 안입니다.",
    "flat": "목표 0, 보유 없음.",
    "spread": "호가 스프레드가 30bp를 넘습니다.",
    "basis": "마크가 ETF 가격과 5% 넘게 벌어졌습니다.",
}


def public_summary(
    today: str,
    live: bool,
    stop: Optional[str],
    book: Dict[str, Any],
    equity: float,
    positions_after: Dict[str, float],
    marks: Dict[str, float],
    orders: List[Dict[str, Any]],
    need: float,
) -> Dict[str, Any]:
    """공개용. 금액·수량·주문번호 없이 비중과 사유만."""
    weights = book.get("weights") or {}
    rows = []
    for code in TRADE_ORDER:
        symbols = [symbol for symbol, _ in legs_of(code)]
        found = [o for o in orders if o["symbol"] in symbols]
        # 나눠 담는 슬리브는 한 계약이라도 주문했으면 주문으로 본다.
        placed = [o for o in found if o.get("action") == "order"]
        order = (placed or found or [{}])[0]
        actual = (
            sum(positions_after.get(s, 0.0) * marks.get(s, 0.0) for s in symbols)
            / equity
            if equity > 0
            else 0.0
        )
        row = {
            "code": code,
            "target": float(weights.get(code) or 0),
            "actual": actual,
            "action": order.get("action") or ("halt" if stop else "none"),
            "reason": PUBLIC_REASON.get(order.get("reason_code") or "", "")
            or ("거래대금 한도로 줄였습니다." if order.get("note") else ""),
            "reason_code": order.get("reason_code") or "",
        }
        if placed:
            row["side"] = order["side"]
            for key in ("fill_ratio", "slippage_bp"):
                pairs = [(o[key], o.get("notional") or 0) for o in placed if o.get(key) is not None]
                total = sum(size for _, size in pairs)
                row[key] = (
                    sum(value * size for value, size in pairs) / total if total > 0 else None
                )
            if len(symbols) > 1:
                row["legs"] = [
                    {
                        "code": ALLOW[o["symbol"]],
                        "action": o.get("action"),
                        "side": o.get("side"),
                        "fill_ratio": o.get("fill_ratio"),
                        "reason": PUBLIC_REASON.get(o.get("reason_code") or "", ""),
                    }
                    for o in found
                ]
        rows.append(row)
    return {
        "date": today,
        "time": datetime.now(KST).strftime("%H:%M"),
        "mode": "live" if live else "paper",
        "halted": stop,
        "rows": rows,
        "target_gross": sum(abs(r["target"]) for r in rows),
        "actual_gross": sum(abs(r["actual"]) for r in rows),
        "tracking_gap": sum(abs(r["target"] - r["actual"]) for r in rows),
        # 기준금액이 모든 목표 슬리브를 최소 주문(5 USDT) 위로 올릴 만큼 큰가. 실제 지갑 여유는 live_book.account.
        "base_need_ratio": (need / equity) if equity > 0 and need > 0 else 0.0,
        "base_ok": equity >= need if need > 0 else True,
    }


def _inject_public(summary: Dict[str, Any]) -> None:
    _write(LIVE_PUBLIC, summary)
    for path in (BOOK_PATH, os.path.join(SNAPSHOT_DIR, summary["date"] + ".json")):
        if not os.path.exists(path):
            continue
        with open(path, "r", encoding="utf-8") as handle:
            payload = json.load(handle)
        payload["live"] = summary
        _write(path, payload)


def _positions(client: Binance) -> Dict[str, Dict[str, float]]:
    out = {}
    for row in client.request("GET", "/fapi/v2/positionRisk"):
        symbol = row.get("symbol")
        if symbol in ALLOW:
            out[symbol] = {
                "qty": float(row.get("positionAmt") or 0),
                "mark": float(row.get("markPrice") or 0),
            }
    return out


def run(live: bool) -> None:
    book = load_book(BOOK_PATH)
    today = datetime.now(KST).strftime("%Y-%m-%d")
    mode = _env("ETF_MODE") or "paper"
    confirm = _env("ETF_LIVE_CONFIRM")
    if live and (mode != "live" or confirm != "YES"):
        raise SystemExit("실주문은 ETF_MODE=live 와 ETF_LIVE_CONFIRM=YES 가 함께 있어야 합니다.")
    problems = check_book(book, today)
    if problems and live:
        raise SystemExit("장부 검사 실패: " + " ".join(problems))
    for problem in problems:
        print("경고:", problem)
    stop = halted()
    equity = float(_env("ETF_PAPER_EQUITY") or 10000)
    positions = {symbol: 0.0 for symbol in ALLOW}
    client: Optional[Binance] = None
    if live:
        key = _env("BINANCE_API_KEY")
        secret = _env("BINANCE_API_SECRET")
        if not key or not secret:
            raise SystemExit("BINANCE_API_KEY / BINANCE_API_SECRET 이 없습니다.")
        client = Binance(key, secret)
        dual = client.request("GET", "/fapi/v1/positionSide/dual")
        if dual.get("dualSidePosition"):
            raise SystemExit("헤지 모드입니다. 원웨이 모드에서만 맞춥니다. 계정 설정은 바꾸지 않았습니다.")
        account = client.request("GET", "/fapi/v2/account")
        # 상한 계산은 계좌 증거금 전체(Multi-Assets: USDT+USDC+FDUSD, 평가손익 포함).
        equity = float(account.get("totalMarginBalance") or 0) or usdt_wallet(account)
        if equity <= 0:
            raise SystemExit("선물 지갑 잔고가 0입니다.")
        positions = {symbol: row["qty"] for symbol, row in _positions(client).items()}
        for symbol in ALLOW:
            positions.setdefault(symbol, 0.0)
    wallet = equity
    leverage = int(_env("ETF_LEVERAGE") or LIVE_LEVERAGE)
    if live:
        gross_target = sum(abs(float(v or 0)) for v in (book.get("weights") or {}).values())
        equity = sizing_base(
            wallet, _env("ETF_SIZING_USDT") or str(SIZING_USDT), leverage, gross_target
        )
        print("증거금 %.2f USDT, 운용 기준금액 %.2f USDT, 레버리지 %d배" % (wallet, equity, leverage))
        if client is not None:
            log_sizing(equity)
    specs = load_filters()
    market = load_market()
    max_order = order_cap(equity, live, _env("ETF_MAX_ORDER_USDT"))
    orders = target_orders(book, equity, positions, max_order, specs, market)
    need = min_equity(book.get("weights") or {}, specs)
    _print_orders(orders, equity, live)
    if need > equity:
        print(
            "지갑 %.0f USDT로는 모든 슬리브를 담을 수 없습니다. 최소 약 %.0f USDT가 필요합니다." % (equity, need)
        )
    if stop:
        print(stop)
    results = []
    if live and client is not None and not stop:
        for order in orders:
            if order["action"] != "order":
                continue
            client.request(
                "POST",
                "/fapi/v1/leverage",
                {"symbol": order["symbol"], "leverage": leverage},
            )
            params = {
                "symbol": order["symbol"],
                "side": order["side"],
                "type": "LIMIT",
                "timeInForce": "IOC",
                "quantity": order["quantity"],
                "price": order["price"],
                "newOrderRespType": "RESULT",
            }
            if order["reduceOnly"]:
                params["reduceOnly"] = "true"
            result = client.request("POST", "/fapi/v1/order", params)
            filled = float(result.get("executedQty") or 0)
            avg = float(result.get("avgPrice") or 0)
            if filled > 0 and avg <= 0 and result.get("orderId"):
                detail = client.request(
                    "GET",
                    "/fapi/v1/order",
                    {"symbol": order["symbol"], "orderId": result["orderId"]},
                )
                avg = float(detail.get("avgPrice") or 0)
            order["fill_ratio"] = (
                filled / order["quantity"] if order["quantity"] else 0.0
            )
            if filled > 0 and avg > 0:
                sign = 1.0 if order["side"] == "BUY" else -1.0
                order["slippage_bp"] = sign * (avg / order["mark"] - 1.0) * 1e4
            results.append(result)
            print(
                "  접수 %s status=%s 체결 %.0f%%"
                % (order["symbol"], result.get("status"), order["fill_ratio"] * 100)
            )
    if not live or client is None:
        print("주문을 보내지 않았습니다.")
        after = {symbol: positions.get(symbol, 0.0) for symbol in ALLOW}
        marks = {symbol: market[symbol]["mark"] for symbol in ALLOW}
    else:
        state = _positions(client)
        after = {symbol: state.get(symbol, {}).get("qty", 0.0) for symbol in ALLOW}
        marks = {
            symbol: state.get(symbol, {}).get("mark") or market[symbol]["mark"]
            for symbol in ALLOW
        }
        _write(
            os.path.join(LIVE_DIR, today + ".json"),
            {
                "date": today,
                "wallet": wallet,
                "sizing": equity,
                "leverage": leverage,
                "positions_before": positions,
                "positions_after": after,
                "marks": marks,
                "orders": orders,
                "results": results,
                "halted": stop,
            },
        )
    if live:
        _inject_public(
            public_summary(today, live, stop, book, equity, after, marks, orders, need)
        )


def main() -> None:
    parser = argparse.ArgumentParser(description="dream-etf 리밸런스")
    parser.add_argument("--live", action="store_true", help="실주문. 환경 변수 확인이 없으면 거부합니다.")
    args = parser.parse_args()
    run(args.live)


if __name__ == "__main__":
    main()
