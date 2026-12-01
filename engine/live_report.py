"""dream-etf 실계좌 성과. 읽기 전용(주문 없음).

계좌는 다른 거래와 같이 쓰므로 손익은 포트폴리오 심볼(DRAM·ARTY·XBI·XLE·TMF)만 모은다.
수익률 기준은 운용 기준금액(rebalance.sizing_base)이다.

    python -m engine.live_report          # BFut 키로 읽어 latest.json 의 live_book 갱신

기록: state/live_book.json(시점별 손익, 커밋 안 함). 공개 파일에는 주문번호를 넣지 않는다.
"""
from __future__ import annotations

import json
import math
import os
import sys
import time
from datetime import datetime
from typing import Any, Dict, List, Optional

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from engine.rebalance import (  # noqa: E402
    ALLOW,
    BOOK_PATH,
    SNAPSHOT_DIR,
    Binance,
    _env,
    _write,
    sizing_base,
)
from pipeline.config import KST, LIVE_LEVERAGE, SLEEVE_ORDER, SYMBOLS  # noqa: E402

BOOK_STATE = os.path.join(ROOT, "state", "live_book.json")
BOOK_FULL = os.path.join(ROOT, "state", "live_book_full.json")  # 금액 포함 원본(비공개)
BOOK_PUBLIC = os.path.join(ROOT, "state", "live_book_public.json")  # 비율만(공개 파일에 들어감)
DAY_MS = 86400 * 1000
# 변동성·샤프·소르티노는 일간 수익이 이만큼 쌓인 뒤에만 낸다. 며칠치 샤프(예: 19)는 의미가 없다.
MIN_STAT_DAYS = 20


def _f(value: Any) -> float:
    try:
        return float(value or 0)
    except (TypeError, ValueError):
        return 0.0


def _kst(ms: int) -> str:
    return datetime.fromtimestamp(ms / 1000.0, KST).strftime("%Y-%m-%d %H:%M")


def _load_state() -> Dict[str, Any]:
    if os.path.exists(BOOK_STATE):
        with open(BOOK_STATE, "r", encoding="utf-8") as handle:
            return json.load(handle)
    return {"history": []}


def _trades(
    client: Binance, symbol: str, start_ms: Optional[int]
) -> List[Dict[str, Any]]:
    """start 부터 7일 창으로 끝까지 모은다(userTrades 한 번 조회는 7일까지)."""
    now = int(time.time() * 1000)
    if start_ms is None:
        return client.request(
            "GET", "/fapi/v1/userTrades", {"symbol": symbol, "limit": 1000}
        )
    out: List[Dict[str, Any]] = []
    lo = start_ms
    while lo < now:
        hi = min(now, lo + 7 * DAY_MS - 1)
        out.extend(
            client.request(
                "GET",
                "/fapi/v1/userTrades",
                {"symbol": symbol, "startTime": lo, "endTime": hi, "limit": 1000},
            )
        )
        lo = hi + 1
    return out


def _income(client: Binance, start_ms: int) -> List[Dict[str, Any]]:
    out: List[Dict[str, Any]] = []
    lo = start_ms
    while True:
        rows = client.request(
            "GET", "/fapi/v1/income", {"startTime": lo, "limit": 1000}
        )
        out.extend(rows)
        if len(rows) < 1000:
            break
        lo = int(rows[-1]["time"]) + 1
    return [row for row in out if row.get("symbol") in ALLOW]


def daily_metrics(history: List[Dict[str, Any]], base: float) -> Dict[str, Any]:
    """시점 기록에서 날짜별 마지막 값을 골라 일간 수익률 지표를 만든다."""
    closes: Dict[str, float] = {}
    for row in history:
        closes[row["t"][:10]] = float(row["net"])
    days = sorted(closes)
    values = [base + closes[day] for day in days]
    out: Dict[str, Any] = {"n_days": len(days), "start": days[0] if days else None}
    if not values or base <= 0:
        return out
    peak = base
    maxdd = 0.0
    for value in values:
        peak = max(peak, value)
        maxdd = min(maxdd, value / peak - 1.0)
    rets = []
    prev = base
    for value in values:
        rets.append(value / prev - 1.0)
        prev = value
    out.update(
        {
            "cum": values[-1] / base - 1.0,
            "maxdd": maxdd,
            "best": max(rets),
            "worst": min(rets),
            "win_rate": sum(1 for r in rets if r > 0) / float(len(rets)),
        }
    )
    if len(rets) >= MIN_STAT_DAYS:
        mean = sum(rets) / len(rets)
        var = sum((r - mean) ** 2 for r in rets) / (len(rets) - 1)
        vol = math.sqrt(max(var, 0.0)) * math.sqrt(365.0)
        out["vol"] = vol
        out["sharpe"] = (mean * 365.0 / vol) if vol > 1e-12 else None
        down = math.sqrt(sum(min(0.0, r) ** 2 for r in rets) / len(rets)) * math.sqrt(
            365.0
        )
        out["sortino"] = (mean * 365.0 / down) if down > 1e-12 else None
    if len(rets) >= 30:
        out["cagr"] = (values[-1] / base) ** (365.0 / len(rets)) - 1.0
    return out


def build(client: Binance, state: Dict[str, Any]) -> Dict[str, Any]:
    now_ms = int(time.time() * 1000)
    account = client.request("GET", "/fapi/v2/account")
    wallet = _f(account.get("totalWalletBalance"))
    leverage = int(_env("ETF_LEVERAGE") or LIVE_LEVERAGE)
    base = float(
        state.get("base") or sizing_base(wallet, _env("ETF_SIZING_USDT"), leverage)
    )
    risks = {
        row["symbol"]: row
        for row in client.request("GET", "/fapi/v2/positionRisk")
        if row.get("symbol") in ALLOW
    }

    start_ms = state.get("start_ms")
    trades: List[Dict[str, Any]] = []
    for symbol in ALLOW:
        trades.extend(_trades(client, symbol, start_ms))
    trades.sort(key=lambda row: int(row["time"]))
    if start_ms is None:
        if not trades:
            raise SystemExit("포트폴리오 심볼 체결 기록이 없습니다. 첫 주문 뒤에 다시 실행하세요.")
        start_ms = int(trades[0]["time"])
        state["start_ms"] = start_ms
        state["base"] = base
    trades = [row for row in trades if int(row["time"]) >= start_ms]
    income = _income(client, start_ms)

    realized = sum(_f(row.get("realizedPnl")) for row in trades)
    fee = sum(
        _f(row.get("commission"))
        for row in trades
        if row.get("commissionAsset") in ("USDT", "USDC")
    )
    funding = sum(
        _f(row.get("income"))
        for row in income
        if row.get("incomeType") == "FUNDING_FEE"
    )
    positions = []
    unrealized = 0.0
    gross = 0.0
    for code in SLEEVE_ORDER:
        row = risks.get(SYMBOLS[code]) or {}
        qty = _f(row.get("positionAmt"))
        mark = _f(row.get("markPrice"))
        entry = _f(row.get("entryPrice"))
        upnl = _f(row.get("unRealizedProfit"))
        notional = qty * mark
        unrealized += upnl
        gross += abs(notional)
        positions.append(
            {
                "code": code,
                "qty": qty,
                "entry": entry,
                "mark": mark,
                "notional": notional,
                "weight": notional / base if base else 0.0,
                "upnl": upnl,
                "upnl_pct": (mark / entry - 1.0) * (1 if qty >= 0 else -1)
                if entry > 0 and qty
                else None,
                "liq": _f(row.get("liquidationPrice")) or None,
            }
        )
    net = realized + unrealized + funding - fee
    point = {
        "t": _kst(now_ms),
        "net": net,
        "realized": realized,
        "unrealized": unrealized,
        "funding": funding,
        "fee": fee,
        "gross": gross,
    }
    history = [row for row in state.get("history") or [] if row["t"] != point["t"]]
    history.append(point)
    state["history"] = history[-5000:]

    fills = []
    for row in trades[-100:]:
        code = ALLOW.get(row["symbol"], row["symbol"])
        fills.append(
            {
                "time": _kst(int(row["time"])),
                "code": code,
                "side": row.get("side"),
                "qty": _f(row.get("qty")),
                "price": _f(row.get("price")),
                "quote": _f(row.get("quoteQty")),
                "fee": _f(row.get("commission")),
                "realized": _f(row.get("realizedPnl")),
                "maker": bool(row.get("maker")),
            }
        )
    turnover = sum(_f(row.get("quoteQty")) for row in trades)
    return {
        "asof": _kst(now_ms),
        "start": _kst(start_ms),
        "base": base,
        "leverage": leverage,
        "account": {
            "wallet_usdt": wallet,
            "margin_balance": _f(account.get("totalMarginBalance")),
            "available": _f(account.get("availableBalance")),
            "initial_margin": _f(account.get("totalInitialMargin")),
            "note": "계좌 전체 값입니다. 다른 거래와 같이 쓰는 계좌라 손익은 포트폴리오 심볼만 따로 셉니다.",
        },
        "pnl": {
            "realized": realized,
            "unrealized": unrealized,
            "funding": funding,
            "fee": fee,
            "net": net,
            "value": base + net,
            "ret_base": net / base if base else 0.0,
            "gross": gross,
            "gross_pct": gross / base if base else 0.0,
            "turnover": turnover,
            "n_fills": len(trades),
        },
        "positions": positions,
        "fills": list(reversed(fills)),
        "metrics": daily_metrics(state["history"], base),
        "history": [
            {"t": row["t"], "value": base + row["net"], "net": row["net"]}
            for row in state["history"]
        ],
    }


def _ratio(num: float, den: float) -> Optional[float]:
    return (num / den) if den and den > 0 else None


def public_view(report: Dict[str, Any]) -> Dict[str, Any]:
    """공개 사이트용. 투자금액·손익(USDT)은 보여 주고, 주문번호만 뺀다."""
    base = float(report.get("base") or 0)
    lev = int(report.get("leverage") or 1)
    acc = report.get("account") or {}
    pnl = report.get("pnl") or {}
    margin = _f(acc.get("margin_balance")) or _f(acc.get("wallet_usdt"))
    gross = _f(pnl.get("gross"))
    from pipeline.config import GROSS_CAP

    def of_base(value: Any) -> Optional[float]:
        return _ratio(_f(value), base)

    def money(value: Any) -> Optional[float]:
        v = _f(value)
        return round(v, 4) if v is not None else None

    view = {
        "asof": report.get("asof"),
        "start": report.get("start"),
        "base": money(base),
        "leverage": lev,
        "public": True,
        "account": {
            "wallet_usdt": money(acc.get("wallet_usdt")),
            "margin_balance": money(acc.get("margin_balance")),
            "available": money(acc.get("available")),
            "initial_margin": money(acc.get("initial_margin")),
            "base_vs_wallet": _ratio(base, margin),
            "exposure_wallet": _ratio(gross, margin),
            "book_margin_use": _ratio(gross / max(lev, 1), margin),
            "account_margin_use": _ratio(_f(acc.get("initial_margin")), margin),
            "cap_margin_use": _ratio(base * GROSS_CAP / max(lev, 1), margin),
            "note": "금액은 USDT. 지갑·증거금은 계좌 전체 값이고, 손익·보유는 포트폴리오 심볼만 따로 셉니다.",
        },
        "pnl": {
            "ret_base": pnl.get("ret_base"),
            "realized": of_base(pnl.get("realized")),
            "unrealized": of_base(pnl.get("unrealized")),
            "funding": of_base(pnl.get("funding")),
            "fee": of_base(pnl.get("fee")),
            "realized_usdt": money(pnl.get("realized")),
            "unrealized_usdt": money(pnl.get("unrealized")),
            "funding_usdt": money(pnl.get("funding")),
            "fee_usdt": money(pnl.get("fee")),
            "net_usdt": money(pnl.get("net")),
            "value_usdt": money(pnl.get("value")),
            "gross_usdt": money(pnl.get("gross")),
            "gross_pct": pnl.get("gross_pct"),
            "turnover_pct": of_base(pnl.get("turnover")),
            "turnover_usdt": money(pnl.get("turnover")),
            "n_fills": pnl.get("n_fills"),
        },
        "positions": [
            {
                "code": row["code"],
                "held": abs(_f(row.get("qty"))) > 0,
                "qty": money(row.get("qty")),
                "notional": money(row.get("notional")),
                "weight": row.get("weight"),
                "entry": row.get("entry"),
                "mark": row.get("mark"),
                "upnl": money(row.get("upnl")),
                "upnl_pct": row.get("upnl_pct"),
                "contrib": of_base(row.get("upnl")),
            }
            for row in report.get("positions") or []
        ],
        "fills": [
            {
                "time": row.get("time"),
                "code": row.get("code"),
                "side": row.get("side"),
                "qty": money(row.get("qty")),
                "price": row.get("price"),
                "quote": money(row.get("quote")),
                "weight": of_base(row.get("quote")),
                "fee": money(row.get("fee")),
                "fee_bp": (_f(row.get("fee")) / _f(row.get("quote")) * 1e4)
                if _f(row.get("quote")) > 0
                else None,
                "realized": of_base(row.get("realized")),
                "realized_usdt": money(row.get("realized")),
                "maker": row.get("maker"),
            }
            for row in report.get("fills") or []
        ],
        "metrics": report.get("metrics") or {},
        "history": [
            {
                "t": row["t"],
                "ret": of_base(row.get("net")),
                "net_usdt": money(row.get("net")),
                "value_usdt": money(
                    row.get("value")
                    if row.get("value") is not None
                    else base + _f(row.get("net"))
                ),
            }
            for row in report.get("history") or []
        ],
    }
    try:
        from engine.peers import build_peers

        view["peers"] = build_peers(
            str(view.get("start") or ""),
            base,
            list(view.get("history") or []),
        )
    except Exception as exc:  # 네트워크 실패 시에도 실계좌는 공개
        print("peer 비교 생략:", repr(exc)[:160])
        view["peers"] = report.get("peers") or []
    return view


def publish(report: Dict[str, Any]) -> None:
    today = report["asof"][:10]
    _write(BOOK_FULL, report)
    view = public_view(report)
    _write(BOOK_PUBLIC, view)
    for path in (BOOK_PATH, os.path.join(SNAPSHOT_DIR, today + ".json")):
        if not os.path.exists(path):
            continue
        with open(path, "r", encoding="utf-8") as handle:
            payload = json.load(handle)
        payload["live_book"] = view
        _write(path, payload)


def run(client: Optional[Binance] = None) -> Dict[str, Any]:
    if client is None:
        key = _env("BINANCE_API_KEY")
        secret = _env("BINANCE_API_SECRET")
        if not key or not secret:
            raise SystemExit("BINANCE_API_KEY / BINANCE_API_SECRET 이 없습니다.")
        client = Binance(key, secret)
    state = _load_state()
    report = build(client, state)
    _write(BOOK_STATE, state)
    publish(report)
    pnl = report["pnl"]
    print(
        "실계좌 %s  기준 %.0f  순손익 %+.2f (실현 %+.2f, 평가 %+.2f, 펀딩 %+.2f, 수수료 -%.2f)  수익률 %+.2f%%"
        % (
            report["asof"],
            report["base"],
            pnl["net"],
            pnl["realized"],
            pnl["unrealized"],
            pnl["funding"],
            pnl["fee"],
            pnl["ret_base"] * 100,
        )
    )
    return report


def main() -> None:
    from engine.credentials import load_binance_env

    load_binance_env(override=True)
    run()


if __name__ == "__main__":
    main()
