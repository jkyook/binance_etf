"""dream-etf 목표 비중을 바이낸스 USD-M 계정에 맞춘다.

기본은 종이 주문입니다. 실주문은 아래 세 가지가 모두 있을 때만 나갑니다.

    ETF_MODE=live
    ETF_LIVE_CONFIRM=YES
    --live

대상 심볼은 DRAMUSDT, ARTYUSDT, XBIUSDT, TMFUSDT 뿐입니다.
다른 포지션은 읽지도, 닫지도 않습니다.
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
from typing import Any, Dict, Optional

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from pipeline.book import SLEEVE_ORDER, SYMBOLS  # noqa: E402

FAPI = "https://fapi.binance.com"
BOOK_PATH = os.path.join(ROOT, "site", "data", "latest.json")
ALLOW = {SYMBOLS[code]: code for code in SLEEVE_ORDER}


def _env(name: str) -> str:
    raw = (os.environ.get(name) or "").strip()
    if len(raw) >= 2 and raw[0] == raw[-1] and raw[0] in ("'", '"'):
        raw = raw[1:-1]
    return raw


def load_book(path: str) -> Dict[str, Any]:
    if not os.path.exists(path):
        raise SystemExit("목표 비중이 없습니다. 먼저 python pipeline/run_daily.py 를 실행하세요.")
    with open(path, "r", encoding="utf-8") as handle:
        return json.load(handle)


def public_get(path: str) -> Any:
    request = urllib.request.Request(
        FAPI + path,
        headers={"User-Agent": "dream-etf/1.0"},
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


def floor_step(qty: float, step: float) -> float:
    if step <= 0:
        return qty
    units = math.floor((qty / step) + 1e-9)
    return round(units * step, 8)


def limit_price(mark: float, side: str, tick: float, slip: float = 0.001) -> str:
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


def target_orders(
    book: Dict[str, Any],
    equity: float,
    positions: Dict[str, float],
    max_order: float,
    specs: Dict[str, Dict[str, float]],
) -> list:
    weights = book.get("weights") or {}
    sleeves = {row["code"]: row for row in book.get("sleeves") or []}
    orders = []
    for code in SLEEVE_ORDER:
        symbol = SYMBOLS[code]
        card = sleeves.get(code) or {}
        mark = float(card.get("mark") or 0)
        if mark <= 0:
            raise SystemExit("%s 마크 가격이 없습니다. 일일 분석을 다시 실행하세요." % symbol)
        spec = specs[symbol]
        current = float(positions.get(symbol) or 0)
        target_notional = equity * float(weights.get(code) or 0)
        target_qty = target_notional / mark
        if abs(target_notional) < spec["min_notional"]:
            target_qty = 0.0
        delta = target_qty - current
        reduce_only = abs(target_qty) < 1e-12 and abs(current) > 0
        qty = floor_step(abs(delta), spec["step"])
        if qty < spec["min_qty"]:
            orders.append(
                {
                    "symbol": symbol,
                    "action": "skip",
                    "reason": "최소 수량 미만",
                    "current_qty": current,
                    "target_qty": target_qty,
                }
            )
            continue
        notional = qty * mark
        if notional - max_order > 1e-6:
            raise SystemExit(
                "%s 주문 명목 %.0f USDT가 한도 %.0f 를 넘습니다. ETF_MAX_ORDER_USDT 를 확인하세요."
                % (symbol, notional, max_order)
            )
        if notional < spec["min_notional"] and not reduce_only:
            orders.append(
                {
                    "symbol": symbol,
                    "action": "skip",
                    "reason": "최소 명목 미만",
                    "current_qty": current,
                    "target_qty": target_qty,
                }
            )
            continue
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
                "reduceOnly": reduce_only,
                "current_qty": current,
                "target_qty": target_qty,
                "notional": notional,
            }
        )
    return orders


def order_cap(equity: float, live: bool, configured: str) -> float:
    """수동 실행의 기본 한도는 500 USDT. 예약 실주문은 지갑의 30%까지 허용한다.

    장부 자체가 종목 25%, 총노출 60%를 넘기지 않는다.
    """
    text = (configured or "").strip()
    if text:
        return float(text)
    if live:
        return max(500.0, equity * 0.30)
    return 500.0


def _print_orders(orders: list, equity: float, live: bool) -> None:
    mode = "실주문" if live else "종이"
    print("%s  equity %.2f USDT" % (mode, equity))
    for order in orders:
        if order["action"] == "skip":
            print("  %s 유지 (%s)" % (order["symbol"], order["reason"]))
            continue
        print(
            "  %s %s %s qty %s @ %s  reduceOnly=%s  ~%.2f USDT"
            % (
                order["side"],
                order["symbol"],
                order["type"],
                order["quantity"],
                order["price"],
                order["reduceOnly"],
                order["notional"],
            )
        )


def run(live: bool) -> None:
    book = load_book(BOOK_PATH)
    mode = _env("ETF_MODE") or "paper"
    confirm = _env("ETF_LIVE_CONFIRM")
    if live and (mode != "live" or confirm != "YES"):
        raise SystemExit("실주문은 ETF_MODE=live 와 ETF_LIVE_CONFIRM=YES 가 함께 있어야 합니다.")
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
        equity = float(account.get("totalWalletBalance") or 0)
        if equity <= 0:
            raise SystemExit("선물 지갑 잔고가 0입니다.")
        risks = client.request("GET", "/fapi/v2/positionRisk")
        for row in risks:
            symbol = row.get("symbol")
            if symbol in ALLOW:
                positions[symbol] = float(row.get("positionAmt") or 0)
        for symbol in ALLOW:
            client.request(
                "POST", "/fapi/v1/leverage", {"symbol": symbol, "leverage": 1}
            )
    max_order = order_cap(equity, live, _env("ETF_MAX_ORDER_USDT"))
    orders = target_orders(book, equity, positions, max_order, load_filters())
    _print_orders(orders, equity, live)
    if not live or client is None:
        print("주문을 보내지 않았습니다.")
        return
    for order in orders:
        if order["action"] != "order":
            continue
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
        print(
            "  접수 %s %s status=%s"
            % (order["symbol"], result.get("orderId"), result.get("status"))
        )


def main() -> None:
    parser = argparse.ArgumentParser(description="dream-etf 리밸런스")
    parser.add_argument("--live", action="store_true", help="실주문. 환경 변수 확인이 없으면 거부합니다.")
    args = parser.parse_args()
    run(args.live)


if __name__ == "__main__":
    main()
