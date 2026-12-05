"""종이 장부. 실계좌와 같은 거래 밴드를 써서 비교할 수 있게 한다."""
from __future__ import annotations

from typing import Any, Dict, List

from pipeline.config import FEE_ONE_WAY, REBALANCE_BAND, TRADE_ORDER as SLEEVE_ORDER


def new_ledger(start_equity: float = 10000.0) -> Dict[str, Any]:
    return {
        "book": "dream-etf",
        "start_equity": start_equity,
        "equity": start_equity,
        "days": [],
    }


def apply_mark(
    ledger: Dict[str, Any],
    asof: str,
    weights: Dict[str, float],
    marks: Dict[str, float],
    stance: str,
    band: float = REBALANCE_BAND,
) -> Dict[str, Any]:
    """전일 명목을 마크로 평가해 손익을 잡고, 밴드를 넘는 슬리브만 목표로 바꾼다.

    목표가 0인 슬리브는 밴드와 상관없이 닫는다. 같은 날짜를 다시 돌리면 그날 행을 교체한다.
    """
    days: List[Dict[str, Any]] = ledger.setdefault("days", [])
    if days and days[-1].get("date") == asof:
        days.pop()
    start = float(ledger.get("start_equity") or 10000.0)
    prev = days[-1] if days else None
    clean_marks = {k: float(marks[k]) for k in SLEEVE_ORDER if marks.get(k)}

    market_pnl = 0.0
    held = {k: 0.0 for k in SLEEVE_ORDER}
    if prev is not None:
        for key in SLEEVE_ORDER:
            prev_mark = float((prev.get("marks") or {}).get(key) or 0)
            prev_notional = float((prev.get("notionals") or {}).get(key) or 0)
            now_mark = clean_marks.get(key) or 0
            if prev_mark > 0 and now_mark > 0:
                held[key] = prev_notional * (now_mark / prev_mark)
                market_pnl += held[key] - prev_notional
            else:
                held[key] = prev_notional
    base = float(prev["equity"]) if prev else start
    equity_before = base + market_pnl

    target = {k: equity_before * float(weights.get(k) or 0.0) for k in SLEEVE_ORDER}
    skipped = []
    for key in SLEEVE_ORDER:
        if target[key] != 0 and abs(target[key] - held[key]) < band * equity_before:
            target[key] = held[key]
            if held[key] != 0:
                skipped.append(key)
    turnover = sum(abs(target[k] - held[k]) for k in SLEEVE_ORDER)
    fee = turnover * FEE_ONE_WAY
    equity = equity_before - fee
    actual = {k: (target[k] / equity if equity else 0.0) for k in SLEEVE_ORDER}
    row = {
        "date": asof,
        "equity": equity,
        "pnl": equity - base,
        "market_pnl": market_pnl,
        "fee": fee,
        "turnover": turnover / equity_before if equity_before else 0.0,
        "ret": (equity / base - 1.0) if base else 0.0,
        "cum": equity / start - 1.0,
        "weights": actual,
        "targets": {k: float(weights.get(k) or 0.0) for k in SLEEVE_ORDER},
        "held_in_band": skipped,
        "marks": {k: clean_marks.get(k) for k in SLEEVE_ORDER},
        "notionals": target,
        "stance": stance,
    }
    days.append(row)
    ledger["equity"] = equity
    return row
