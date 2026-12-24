"""dream-etf 실계좌 성과. 읽기 전용(주문 없음).

계좌는 다른 거래와 같이 쓰므로 손익은 포트폴리오 심볼(DRAM·ARTY·XBI·XLE·XLP 대용(KO·WMT·COST)·XAU·BTC·TMF·SPY 헤지)만 모은다.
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
from typing import Any, Dict, List, Optional, Tuple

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
    usdt_wallet,
)
from pipeline.config import KST, LEG_PARENT, LIVE_LEVERAGE, SLEEVE_LEGS  # noqa: E402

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


COMPONENTS = ("net", "realized", "unrealized", "funding", "fee")


def scaled_returns(
    history: List[Dict[str, Any]], bases: List[Dict[str, Any]]
) -> List[Dict[str, float]]:
    """시점별 누적 수익률(기준금액 대비), 항목별로.

    구간(직전 기록 → 이 기록)의 손익 변화를 그 구간에 실제로 쓴 운용 기준금액(state/sizing_log.json)으로 나눠 더한다.
    × 현재 기준금액 = "처음부터 지금 규모로 운용했다면"의 손익. 더하기라 평가·실현·보유비용·수수료 합이 손익과 맞는다.
    """
    marks = sorted((str(b["t"]), float(b["base"])) for b in bases if float(b.get("base") or 0) > 0)

    def base_at(when: str) -> float:
        out = marks[0][1] if marks else 0.0
        for at, value in marks:
            if at <= when:
                out = value
        return out

    out: List[Dict[str, float]] = []
    acc = {key: 0.0 for key in COMPONENTS}
    prev = {key: 0.0 for key in COMPONENTS}
    for row in history:
        den = base_at(str(row["t"]))
        for key in COMPONENTS:
            value = float(row.get(key) or 0.0)
            if den > 0:
                acc[key] += (value - prev[key]) / den
            prev[key] = value
        out.append(dict(acc))
    return out


def index_levels(history: List[Dict[str, Any]], bases: List[Dict[str, Any]]) -> List[float]:
    """기준지수(운용 개시 = 100). 구간 손익 ÷ 그 구간 운용 기준금액을 곱해 잇는 시간가중 수익률.

    운용 규모를 늘리거나 줄여도 값이 끊기지 않고, 과거 값이 소급해 바뀌지 않는다.
    """
    marks = sorted((str(b["t"]), float(b["base"])) for b in bases if float(b.get("base") or 0) > 0)

    def base_at(when: str) -> float:
        out = marks[0][1] if marks else 0.0
        for at, value in marks:
            if at <= when:
                out = value
        return out

    level, prev = 100.0, 0.0
    out: List[float] = []
    for row in history:
        net = float(row.get("net") or 0.0)
        den = base_at(str(row["t"]))
        if den > 0:
            level *= 1.0 + (net - prev) / den
        prev = net
        out.append(level)
    return out


def chain_returns(history: List[Dict[str, Any]], bases: List[Dict[str, Any]]) -> List[float]:
    return [row["net"] for row in scaled_returns(history, bases)]


def _load_bases(fallback: float) -> List[Dict[str, Any]]:
    path = os.path.join(ROOT, "state", "sizing_log.json")
    if os.path.exists(path):
        try:
            with open(path, "r", encoding="utf-8") as handle:
                rows = json.load(handle)
            if rows:
                return rows
        except (OSError, ValueError):
            pass
    return [{"t": "", "base": fallback}]


def daily_metrics(history: List[Dict[str, Any]], base: float, rets_cum: Optional[List[float]] = None) -> Dict[str, Any]:
    """시점 기록에서 날짜별 마지막 값을 골라 일간 수익률 지표를 만든다(연결 누적수익 기준)."""
    if rets_cum is None:
        rets_cum = [float(row["net"]) / base if base else 0.0 for row in history]
    closes: Dict[str, float] = {}
    for row, cum in zip(history, rets_cum):
        closes[row["t"][:10]] = cum
    days = sorted(closes)
    values = [1.0 + closes[day] for day in days]
    out: Dict[str, Any] = {"n_days": len(days), "start": days[0] if days else None}
    if not values or base <= 0:
        return out
    peak = 1.0
    maxdd = 0.0
    for value in values:
        peak = max(peak, value)
        maxdd = min(maxdd, value / peak - 1.0)
    rets = []
    prev = 1.0
    for value in values:
        rets.append(value / prev - 1.0)
        prev = value
    out.update(
        {
            "cum": values[-1] - 1.0,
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
        out["cagr"] = values[-1] ** (365.0 / len(rets)) - 1.0
    return out


def _index_block(history: List[Dict[str, Any]], bases: List[Dict[str, Any]]) -> Dict[str, Any]:
    levels = index_levels(history, bases)
    rets = [level / 100.0 - 1.0 for level in levels]
    return {
        "start": history[0]["t"] if history else None,
        "value": levels[-1] if levels else 100.0,
        "ret": rets[-1] if rets else 0.0,
        "metrics": daily_metrics(history, 1.0, rets),
        "history": [{"t": row["t"], "v": round(level, 4)} for row, level in zip(history, levels)],
        "bases": bases,
    }


def build(client: Binance, state: Dict[str, Any]) -> Dict[str, Any]:
    now_ms = int(time.time() * 1000)
    account = client.request("GET", "/fapi/v2/account")
    wallet = usdt_wallet(account)
    leverage = int(_env("ETF_LEVERAGE") or LIVE_LEVERAGE)
    base = float(
        state.get("base") or sizing_base(wallet, _env("ETF_SIZING_USDT"), leverage)
    )
    # 구간별 분모 = 그 시점 실주문이 쓴 운용 기준금액(rebalance.log_sizing). 현재 기준금액 = 마지막 값.
    bases = _load_bases(base)
    state["bases"] = bases
    if float(bases[-1].get("base") or 0) > 0:
        base = float(bases[-1]["base"])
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
    for symbol, code in ALLOW.items():
        row = risks.get(symbol) or {}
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
                "sleeve": LEG_PARENT.get(code, code),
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
    # 수익률·손익은 "처음부터 지금 운용 규모(기준금액)로 운용했다면"(2026-12-03 사용자 지정):
    # 구간마다 손익을 그때 기준금액으로 나눠 연결한 수익률(시간가중) × 현재 기준금액. 실제 USDT 손익은 net_actual 로 남긴다.
    scaled = scaled_returns(state["history"], bases)
    chain = [row["net"] for row in scaled]
    last_s = scaled[-1] if scaled else {key: 0.0 for key in COMPONENTS}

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
            # 항목도 "처음부터 지금 규모" 환산. 실제 계좌 USDT 는 *_actual.
            "realized": base * last_s["realized"],
            "unrealized": base * last_s["unrealized"],
            "funding": base * last_s["funding"],
            "fee": base * last_s["fee"],
            "realized_actual": realized,
            "unrealized_actual": unrealized,
            "funding_actual": funding,
            "fee_actual": fee,
            "net": base * chain[-1] if chain else net,
            "net_actual": net,
            "value": base * (1.0 + chain[-1]) if chain else base + net,
            "ret_base": chain[-1] if chain else (net / base if base else 0.0),

            "gross": gross,
            "gross_pct": gross / base if base else 0.0,
            "turnover": turnover,
            "n_fills": len(trades),
        },
        "positions": positions,
        "fills": list(reversed(fills)),
        "metrics": daily_metrics(state["history"], base, chain),
        # 두 층 표시(2026-12-03 검토): 기준지수 = 전략 성과(%), actual = 바이낸스 실제 금액. 환산 금액 없음.
        "index": _index_block(state["history"], bases),
        "actual": {
            "base": base,
            "net": net,
            "realized": realized,
            "unrealized": unrealized,
            "funding": funding,
            "fee": fee,
            "gross": gross,
            "invested_pct": gross / base if base else 0.0,
            "turnover": turnover,
            "n_fills": len(trades),
            "history": [{"t": row["t"], "net": row["net"], "gross": row.get("gross")} for row in state["history"]],
        },
        "bases": state.get("bases") or [],
        # 비교(SPY·QQQ·AOR) 시작: 운용 규모를 마지막으로 바꾼 시점. 바꾼 적 없으면 운용 개시.
        "cmp_start": (state.get("bases") or [{}])[-1].get("t") if len(state.get("bases") or []) > 1 else _kst(start_ms),
        "history": [
            {"t": row["t"], "value": base * (1.0 + ret), "net": base * ret, "net_actual": row["net"], "ret": ret}
            for row, ret in zip(state["history"], chain)
        ],
    }


def _ratio(num: float, den: float) -> Optional[float]:
    return (num / den) if den and den > 0 else None


def _load_live_day(day: str) -> Dict[str, Any]:
    path = os.path.join(ROOT, "state", "live", day + ".json")
    if not os.path.exists(path):
        return {}
    with open(path, "r", encoding="utf-8") as handle:
        return json.load(handle)


SECTOR_LABEL = {
    "DRAM": "메모리",
    "ARTY": "AI·테크",
    "XBI": "바이오",
    "XLE": "에너지",
    "KO": "필수소비재 대용, 코카콜라",
    "WMT": "필수소비재 대용, 월마트",
    "COST": "필수소비재 대용, 코스트코",
    "XAU": "금",
    "BTC": "비트코인",
    "TMF": "장기국채",
    "SPY": "시장 헤지(S&P500 숏)",
}


def _sleeve_cards_from(path: str) -> Dict[str, Dict[str, Any]]:
    if not path or not os.path.exists(path):
        return {}
    try:
        with open(path, "r", encoding="utf-8") as handle:
            book = json.load(handle)
    except Exception:
        return {}
    return {str(card.get("code")): card for card in (book.get("sleeves") or [])}


def _load_sleeve_map(day: Optional[str] = None) -> Dict[str, Dict[str, Any]]:
    """체결일 스냅샷을 우선하고, 없으면 최신 장부 카드를 쓴다."""
    if day:
        snap = os.path.join(SNAPSHOT_DIR, day + ".json")
        cards = _sleeve_cards_from(snap)
        if cards:
            return cards
    return _sleeve_cards_from(BOOK_PATH)


def _plain_clip(text: Any, limit: int = 120) -> str:
    """긴 문장을 평이하게 잘라 낸다(전문 메모·수식 문장 제외용)."""
    cleaned = " ".join(str(text or "").split()).strip()
    if not cleaned:
        return ""
    if len(cleaned) <= limit:
        return cleaned
    cut = cleaned[:limit]
    for sep in ("다. ", "요. ", ". ", " — ", " – "):
        idx = cut.rfind(sep)
        if idx >= 36:
            return cut[: idx + len(sep)].rstrip()
    return cut.rstrip(" ,;:·") + "…"


def _soften_regime(text: str) -> str:
    """괄호·슬래시가 많은 국면 문구를 짧게 읽히게 한다."""
    cleaned = _plain_clip(text, 80)
    if "(" in cleaned:
        cleaned = cleaned.split("(", 1)[0].strip(" ·,-")
    return cleaned


def _weight_txt(sleeve: Dict[str, Any]) -> str:
    try:
        w = float(sleeve.get("weight"))
    except (TypeError, ValueError):
        return ""
    if w < 0:
        return ""
    return "약 %.0f%%" % (w * 100.0)


def _action_kind(is_buy: bool, order: Dict[str, Any]) -> str:
    """new / add / cut / exit."""
    try:
        cur_f = (
            float(order["current_qty"])
            if order.get("current_qty") is not None
            else None
        )
        tgt_f = (
            float(order["target_qty"]) if order.get("target_qty") is not None else None
        )
    except (TypeError, ValueError):
        cur_f, tgt_f = None, None
    if is_buy:
        if cur_f is not None and abs(cur_f) < 1e-12:
            return "new"
        return "add"
    if tgt_f is not None and abs(tgt_f) < 1e-12:
        return "exit"
    return "cut"


def _fill_action_line(code: str, kind: str, sleeve: Dict[str, Any]) -> str:
    sector = SECTOR_LABEL.get(code, code)
    w_txt = _weight_txt(sleeve)
    w_bit = (" (목표 비중 %s)" % w_txt) if w_txt else ""
    if kind == "new":
        return "%s(%s)를 새로 편입했습니다%s." % (sector, code, w_bit)
    if kind == "add":
        return "%s(%s) 비중을 늘렸습니다%s." % (sector, code, w_bit)
    if kind == "exit":
        return "%s(%s)를 전량 정리했습니다." % (sector, code)
    return "%s(%s) 비중을 줄였습니다%s." % (sector, code, w_bit)


def _reason_prefix(kind: str) -> str:
    if kind == "new":
        return "편입 이유"
    if kind == "add":
        return "비중을 늘린 이유"
    if kind == "exit":
        return "정리한 이유"
    return "비중을 줄인 이유"


def _outlook_line(sleeve: Dict[str, Any]) -> str:
    """기대 수익·비중 조정을 쉬운 한 줄로."""
    bits: List[str] = []
    try:
        exp12 = float(sleeve["exp12"]) if sleeve.get("exp12") is not None else None
    except (TypeError, ValueError):
        exp12 = None
    if exp12 is not None:
        bits.append("12개월 기대 수익 약 %+.0f%%" % (exp12 * 100.0))
    try:
        tilt = float(sleeve.get("tilt") or 1.0)
    except (TypeError, ValueError):
        tilt = 1.0
    if tilt >= 1.15:
        bits.append("전망이 좋아 기본 비중보다 더 담음")
    elif tilt <= 0.85:
        bits.append("전망이 보수적이라 기본 비중보다 덜 담음")
    if not bits:
        return ""
    return "판단 기준: " + ", ".join(bits) + "."


def _fill_why(
    fill: Dict[str, Any], order: Dict[str, Any], sleeve: Dict[str, Any]
) -> str:
    """체결 사유: 무엇을 했는지 + 명확한 편입/조정 이유 + 시장 분위기."""
    code = str(fill.get("code") or "")
    is_buy = str(fill.get("side") or "").upper() == "BUY"
    if code == "SPY":
        tgt = order.get("target_qty")
        if not is_buy:
            first = "시장 헤지: SPY(S&P500) 숏을 잡거나 늘렸습니다."
        elif tgt is not None and abs(float(tgt)) < 1e-12:
            first = "시장 헤지: SPY 숏을 모두 정리했습니다."
        else:
            first = "시장 헤지: SPY 숏을 줄였습니다(주식 비중이 줄어 헤지도 줄임)."
        return (
            first
            + "\n\n이유: 직전 달 말 기준 SPY 10개월 수익이 마이너스면(미국장 하락 추세) 주식 5종 비중 합만큼 SPY를 숏하고, 플러스로 돌아서면 정리하는 규칙입니다."
        )
    kind = _action_kind(is_buy, order)
    lines: List[str] = [_fill_action_line(code, kind, sleeve)]

    headline = _plain_clip((sleeve or {}).get("headline"), 110)
    if headline:
        # 문장 끝이 아니면 마침표를 붙인다.
        tip = (
            headline if headline.endswith((".", "다", "요", "음", "함")) else headline + "."
        )
        lines.append("%s: %s" % (_reason_prefix(kind), tip))
    elif sleeve.get("blocked"):
        lines.append(
            "%s: %s" % (_reason_prefix(kind), _plain_clip(sleeve.get("blocked"), 120))
        )
    else:
        lines.append(
            "%s: 그날 포트폴리오 목표에 %s(%s) 자리를 두기로 한 결정입니다."
            % (_reason_prefix(kind), SECTOR_LABEL.get(code, code), code)
        )

    outlook = _outlook_line(sleeve or {})
    if outlook:
        lines.append(outlook)

    regime = _soften_regime(str((sleeve or {}).get("regime") or ""))
    if regime:
        lines.append("그때 시장 분위기: " + regime + ".")

    raw_note = str(order.get("note") or "").strip()
    jargon = ("밴드", "IC", "앙상블", "샤프", "펀딩", "USDT")
    if raw_note and not any(token in raw_note for token in jargon):
        lines.append(_plain_clip(raw_note, 100))

    seen = set()
    out: List[str] = []
    for line in lines:
        key = line.strip()
        if not key or key in seen:
            continue
        seen.add(key)
        out.append(key)
    return "\n\n".join(out)


def _match_order(live_day: Dict[str, Any], symbol: str, side: str) -> Dict[str, Any]:
    orders = [o for o in (live_day.get("orders") or []) if o.get("symbol") == symbol]
    side_u = str(side or "").upper()
    for order in orders:
        if (
            order.get("action") == "order"
            and str(order.get("side") or "").upper() == side_u
        ):
            return order
    for order in orders:
        if order.get("action") == "order":
            return order
    return orders[0] if orders else {}


def _public_fills(
    report: Dict[str, Any], base: float, of_base, money
) -> List[Dict[str, Any]]:
    day_cache: Dict[str, Dict[str, Any]] = {}
    sleeve_cache: Dict[str, Dict[str, Dict[str, Any]]] = {}
    out: List[Dict[str, Any]] = []
    # 체결 금액도 계좌현황과 같이 "처음부터 지금 규모" 환산: 실제 금액 × 현재 기준금액 ÷ 체결 당시 기준금액.
    marks = sorted(
        (str(b["t"]), float(b["base"])) for b in report.get("bases") or [] if float(b.get("base") or 0) > 0
    )

    def base_then(when: str) -> float:
        out_base = marks[0][1] if marks else base
        for at, value in marks:
            if at <= when:
                out_base = value
        return out_base or base

    for row in report.get("fills") or []:
        then = base_then(str(row.get("time") or ""))
        scale = (base / then) if then else 1.0
        day = str(row.get("time") or "")[:10]
        if day not in day_cache:
            day_cache[day] = _load_live_day(day)
        if day not in sleeve_cache:
            sleeve_cache[day] = _load_sleeve_map(day)
        live_day = day_cache[day]
        code = str(row.get("code") or "")
        symbol = code + "USDT"
        order = _match_order(live_day, symbol, str(row.get("side") or ""))
        parent = LEG_PARENT.get(code, code)
        sleeve = sleeve_cache[day].get(parent) or {}
        if parent != code and sleeve.get("weight") is not None:
            # 대용 종목의 목표 비중은 슬리브 비중 × 몫
            sleeve = dict(
                sleeve, weight=float(sleeve["weight"]) * dict(SLEEVE_LEGS[parent])[code]
            )
        out.append(
            {
                "time": row.get("time"),
                "code": row.get("code"),
                "side": row.get("side"),
                "qty": money(row.get("qty")),
                "price": row.get("price"),
                "quote": money(_f(row.get("quote")) * scale),
                "quote_actual": money(row.get("quote")),
                "base_then": money(then),
                "weight": _ratio(_f(row.get("quote")), then),
                "fee": money(_f(row.get("fee")) * scale),
                "fee_bp": (_f(row.get("fee")) / _f(row.get("quote")) * 1e4)
                if _f(row.get("quote")) > 0
                else None,
                "realized": _ratio(_f(row.get("realized")), then),
                "realized_usdt": money(_f(row.get("realized")) * scale),
                "maker": row.get("maker"),
                "why": _fill_why(row, order, sleeve),
                "target_qty": order.get("target_qty"),
                "current_qty": order.get("current_qty"),
                "reason_code": order.get("reason_code") or "",
            }
        )
    return _merge_fills(out)


def _merge_fills(rows: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """같은 분·같은 상품·같은 방향으로 쪼개져 체결된 건은 한 건으로 합친다(수량·금액·수수료 합, 가격은 가중평균)."""
    merged: Dict[Tuple[str, str, str], Dict[str, Any]] = {}
    order: List[Tuple[str, str, str]] = []
    for row in rows:
        key = (str(row.get("time") or ""), str(row.get("code") or ""), str(row.get("side") or ""))
        if key not in merged:
            merged[key] = dict(row)
            merged[key]["n_fills"] = 1
            order.append(key)
            continue
        acc = merged[key]
        for field in ("qty", "quote", "quote_actual", "fee", "realized_usdt", "weight", "realized"):
            if row.get(field) is not None:
                acc[field] = round((acc.get(field) or 0.0) + float(row[field]), 6)
        acc["n_fills"] += 1
        if acc.get("qty"):
            acc["price"] = (acc.get("quote_actual") or 0.0) / acc["qty"]
        acc["maker"] = bool(acc.get("maker")) and bool(row.get("maker"))
    out = [merged[key] for key in order]
    for row in out:
        quote = _f(row.get("quote_actual") or row.get("quote"))
        row["fee_bp"] = (_f(row.get("fee")) / _f(row.get("quote")) * 1e4) if _f(row.get("quote")) > 0 else None
        if quote <= 0:
            row["fee_bp"] = None
    return out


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
            "net_actual_usdt": money(pnl.get("net_actual")),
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
                "sleeve": row.get("sleeve") or row["code"],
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
        "fills": _public_fills(report, base, of_base, money),
        "metrics": report.get("metrics") or {},
        "history": [
            {
                "t": row["t"],
                "ret": row.get("ret") if row.get("ret") is not None else of_base(row.get("net")),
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
    # 비교: 운용 개시부터, DREAM 은 "지금 보유 비중을 그때부터 들고 있었다면"(실계좌는 중간에 규모·구성이 바뀜).
    cmp_start = str(view.get("start") or "")
    view["compare"] = None
    try:
        from engine.peers import build_hypo

        held = {
            row["code"]: _f(row.get("notional")) / base
            for row in report.get("positions") or []
            if base and _f(row.get("notional"))
        }
        hypo = build_hypo(cmp_start, base, list(view.get("history") or []), held)
        if hypo:
            view["compare"] = {
                "start": cmp_start,
                "basis": "현재 보유 비중을 운용 개시부터 유지했다고 가정(펀딩·수수료 제외)",
                "weights": hypo["weights"],
                "ret": hypo["ret"],
                "net_usdt": money(hypo["net_usdt"]),
                "history": hypo["history"],
            }
    except Exception as exc:  # 네트워크 실패 시 비교만 생략
        print("현재 비중 가정 비교 생략:", repr(exc)[:160])
    try:
        from engine.peers import build_peers

        view["peers"] = build_peers(
            cmp_start,
            base,
            list(view.get("history") or []),
        )
    except Exception as exc:  # 네트워크 실패 시에도 실계좌는 공개
        print("peer 비교 생략:", repr(exc)[:160])
        view["peers"] = report.get("peers") or []
    idx = report.get("index") or {}
    view["index"] = {
        "start": idx.get("start"),
        "value": idx.get("value"),
        "ret": idx.get("ret"),
        "metrics": idx.get("metrics") or {},
        "history": idx.get("history") or [],
        "bases": [{"t": b.get("t"), "base": money(b.get("base"))} for b in idx.get("bases") or []],
        # 비교 ETF 도 운용 개시 = 100 지수로
        "peers": [
            {
                "code": peer.get("code"),
                "name": peer.get("name"),
                "color": peer.get("color"),
                "value": 100.0 * (1.0 + (peer.get("ret") or 0.0)),
                "ret": peer.get("ret"),
                "history": [round(100.0 * (1.0 + (row.get("ret") or 0.0)), 4) for row in peer.get("history") or []],
            }
            for peer in view.get("peers") or []
        ],
    }
    act = report.get("actual") or {}
    view["actual"] = {
        **{k: money(act.get(k)) for k in ("base", "net", "realized", "unrealized", "funding", "fee", "gross", "turnover")},
        "invested_pct": act.get("invested_pct"),
        "n_fills": act.get("n_fills"),
        "history": [{"t": row["t"], "net": money(row.get("net"))} for row in act.get("history") or []],
    }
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
