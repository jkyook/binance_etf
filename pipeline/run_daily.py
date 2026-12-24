"""여덟 dream 사이트를 읽어 dream-etf 장부를 갱신한다.

사용:
    python pipeline/run_daily.py
    python pipeline/run_daily.py --offline   # 이미 받은 data/archive 사용

네트워크가 필요 없는 배분 규칙은 pipeline/book.py 에 있다.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime
from typing import Any, Dict, Optional, Tuple

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from pipeline.proxy import load_proxy  # noqa: E402
from pipeline import market_hedge  # noqa: E402
from pipeline.rates import load_rates  # noqa: E402
from pipeline.review import load_review  # noqa: E402
from pipeline.track import build_track  # noqa: E402
from pipeline.book import (  # noqa: E402
    KST,
    SLEEVE_ORDER,
    SOURCES,
    SYMBOLS,
    apply_mark,
    build_book,
    new_ledger,
    today_kst,
)
from pipeline.config import (  # noqa: E402
    HISTORY_START,
    LEG_REF,
    LEG_REF_PRICE,
    SLEEVE_LEGS,
    TRADE_ORDER,
    legs_of,
)
from pipeline.signals import funding_estimate  # noqa: E402

FUNDING_DAYS = 30
LIVE_PUBLIC = os.path.join(ROOT, "state", "live_public.json")
LIVE_BOOK_PUBLIC = os.path.join(ROOT, "state", "live_book_public.json")

ARCHIVE = os.path.join(ROOT, "data", "archive")
LEDGER_PATH = os.path.join(ROOT, "data", "ledger.json")
SNAPSHOT_DIR = os.path.join(ROOT, "data", "snapshots")
PUBLIC_PATH = os.path.join(ROOT, "site", "data", "latest.json")
FAPI = "https://fapi.binance.com"


def _get(url: str, timeout: int = 30) -> Any:
    request = urllib.request.Request(url, headers={"User-Agent": "dream-etf/1.0"})
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return json.loads(response.read().decode("utf-8"))


def _write(path: str, payload: Dict[str, Any]) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as handle:
        json.dump(payload, handle, ensure_ascii=False, indent=2)
        handle.write("\n")
    os.replace(tmp, path)


def _trim_sleeve(raw: Dict[str, Any]) -> Dict[str, Any]:
    """가격 경로·뉴스 원문은 버리고 판단에 쓴 필드만 보관한다."""
    model = raw.get("model") or {}
    ensemble = model.get("ensemble") or {}
    slim_ens = {}
    if isinstance(ensemble, dict):
        for key, row in ensemble.items():
            if not isinstance(row, dict):
                continue
            slim_ens[str(key)] = {
                name: row.get(name)
                for name in (
                    "ic_ens",
                    "hit_ens",
                    "w_prior",
                    "w_reg",
                    "w_knn",
                    "oos_mean_pred_ann",
                    "oos_mean_real_ann",
                    "n_oos",
                )
            }
    backtest = raw.get("backtest") or {}
    horizons_bt = []
    for row in backtest.get("by_horizon") or []:
        if not isinstance(row, dict):
            continue
        model_row = row.get("model") or {}
        horizons_bt.append(
            {
                "m": row.get("m"),
                "model": {
                    name: model_row.get(name)
                    for name in (
                        "n",
                        "ic",
                        "dir_hit",
                        "bias",
                        "cover50",
                        "cover80",
                        "mae_med",
                    )
                },
            }
        )
    basket = raw.get("basket") or {}
    cycle = basket.get("cycle") if isinstance(basket.get("cycle"), dict) else {}
    track = raw.get("track_record") or {}
    analysis = raw.get("analysis") or {}
    return {
        "meta": raw.get("meta") or {},
        "analysis": {
            "date": analysis.get("date"),
            "headline": analysis.get("headline"),
            "summary": analysis.get("summary"),
            "regime": analysis.get("regime"),
            "industry_score": analysis.get("industry_score"),
        },
        "horizons": raw.get("horizons") or [],
        "model": {
            "prior_annual": model.get("prior_annual"),
            "shrink": model.get("shrink"),
            "fee": model.get("fee"),
            "ensemble": slim_ens,
        },
        "backtest": {
            "start": backtest.get("start"),
            "n_origins": backtest.get("n_origins"),
            "note": backtest.get("note"),
            "by_horizon": horizons_bt,
        },
        "basket": {
            "vol_ann": basket.get("vol_ann"),
            "max_dd": basket.get("max_dd"),
            "cagr_10y": basket.get("cagr_10y"),
            "cagr_20y": basket.get("cagr_20y"),
            "cycle": {
                name: cycle.get(name)
                for name in (
                    "phase",
                    "pivot",
                    "pivot_date",
                    "months",
                    "change_since_pivot",
                    "median_months",
                    "median_change",
                    "maturity",
                    "from_cycle_high",
                )
            },
        },
        "track_record": {
            "n_snapshots": track.get("n_snapshots"),
            "first_snapshot": track.get("first_snapshot"),
            "n_evaluated": track.get("n_evaluated"),
            "by_horizon": track.get("by_horizon"),
        },
        "history_basket": [
            {"d": row.get("d"), "v": row.get("v")}
            for row in (raw.get("history_basket") or [])
            if str(row.get("d") or "")[:7] >= HISTORY_START and row.get("v")
        ],
    }


def _latest_archive(code: str, before: str) -> Optional[Tuple[str, Dict[str, Any]]]:
    """data/archive/<날짜>/<code>.json 중 before 이전 가장 최근 것."""
    if not os.path.isdir(ARCHIVE):
        return None
    for day in sorted(os.listdir(ARCHIVE), reverse=True):
        if day >= before:
            continue
        path = os.path.join(ARCHIVE, day, code + ".json")
        if os.path.exists(path):
            with open(path, "r", encoding="utf-8") as handle:
                return day, json.load(handle)
    return None


def fetch_sleeves(asof: str, offline: bool) -> Dict[str, Dict[str, Any]]:
    sleeves = {}
    for code in SLEEVE_ORDER:
        dest = os.path.join(ARCHIVE, asof, code + ".json")
        if offline:
            if not os.path.exists(dest):
                raise SystemExit("오프라인 원본이 없습니다: %s" % dest)
            with open(dest, "r", encoding="utf-8") as handle:
                sleeves[code] = json.load(handle)
            continue
        try:
            raw = _get(SOURCES[code])
        except (urllib.error.URLError, TimeoutError, ValueError) as exc:
            # 한 사이트 장애로 장부 전체가 멈추지 않게, 가장 최근 보관본으로 계속한다.
            # 보관본의 분석일이 STALE_DAYS 를 넘기면 그 슬리브는 signals 에서 비중 0 이 된다.
            prev = _latest_archive(code, asof)
            if prev is None:
                # 새로 편입한 슬리브의 사이트가 아직 없으면(보관본도 없음) 그 슬리브만 '오래된 분석'으로 두어 비중 0.
                print("%s 분석 다운로드 실패(보관본 없음) — 이 슬리브는 비중 0: %s" % (code, exc))
                sleeves[code] = {"meta": {"date": "2000-01-01", "price_date": "2000-01-01"}}
                continue
            print("%s 분석 다운로드 실패, %s 보관본 사용: %s" % (code, prev[0], exc))
            sleeves[code] = prev[1]
            continue
        trimmed = _trim_sleeve(raw)
        _write(dest, trimmed)
        sleeves[code] = trimmed
    return sleeves


def _funding_intervals() -> Dict[str, float]:
    """주기가 8시간이 아닌 심볼만 fundingInfo 에 나온다."""
    try:
        rows = _get(FAPI + "/fapi/v1/fundingInfo")
    except (urllib.error.URLError, TimeoutError, ValueError):
        return {}
    out = {}
    for row in rows if isinstance(rows, list) else []:
        hours = row.get("fundingIntervalHours")
        if row.get("symbol") and hours:
            out[str(row["symbol"])] = float(hours)
    return out


def combine_legs(code: str, legs: Dict[str, Dict[str, Any]]) -> Dict[str, Any]:
    """여러 계약으로 담는 슬리브의 시세 한 줄. 가격은 기준가 대비 몫 가중, 펀딩·스프레드는 몫 평균.

    한 계약이라도 가격이 없으면 묶음 가격을 0으로 둔다(장부가 가격 없는 날로 다룬다).
    """
    rows = [(symbol[:-4], share, legs[symbol]) for symbol, share in legs_of(code)]

    def level(field: str) -> float:
        if any(float(row.get(field) or 0) <= 0 for _, _, row in rows):
            return 0.0
        return LEG_REF_PRICE[code] * sum(
            share * float(row[field]) / LEG_REF[leg] for leg, share, row in rows
        )

    def average(field: str) -> Optional[float]:
        if any(row.get(field) is None for _, _, row in rows):
            return None
        return sum(share * float(row[field]) for _, share, row in rows)

    ann = average("funding_ann") or 0.0
    return {
        "symbol": SYMBOLS[code],
        "mark": level("mark"),
        "index": level("index"),
        "funding_ann": ann,
        "funding_raw": average("funding_raw"),
        "funding_n": min(int(row.get("funding_n") or 0) for _, _, row in rows),
        "funding_note": "%s 몫 평균 펀딩은 연 %+.1f%%입니다."
        % ("·".join("%s %.0f%%" % (leg, share * 100) for leg, share, _ in rows), ann * 100),
        "quote_volume": min(
            float(row.get("quote_volume") or 0) / share for _, share, row in rows
        ),
        "spread_bp": average("spread_bp"),
        "legs": {leg: dict(row, share=share) for leg, share, row in rows},
    }


def fetch_marks(asof: str, offline: bool) -> Dict[str, Dict[str, Any]]:
    dest = os.path.join(ARCHIVE, asof, "marks.json")
    if offline:
        if os.path.exists(dest):
            with open(dest, "r", encoding="utf-8") as handle:
                return json.load(handle)
        return {code: {} for code in SLEEVE_ORDER}
    intervals = _funding_intervals()
    since = int((time.time() - FUNDING_DAYS * 86400) * 1000)
    marks: Dict[str, Dict[str, Any]] = {}
    legs: Dict[str, Dict[str, Any]] = {}
    for symbol in [sym for code in TRADE_ORDER for sym, _ in legs_of(code)]:
        try:
            premium = _get(FAPI + "/fapi/v1/premiumIndex?symbol=" + symbol)
            history = _get(
                FAPI
                + "/fapi/v1/fundingRate?symbol=%s&startTime=%d&limit=1000"
                % (symbol, since)
            )
            ticker = _get(FAPI + "/fapi/v1/ticker/24hr?symbol=" + symbol)
            top = _get(FAPI + "/fapi/v1/ticker/bookTicker?symbol=" + symbol)
        except (urllib.error.URLError, TimeoutError, ValueError) as exc:
            raise SystemExit("%s 시세 조회 실패: %s" % (symbol, exc))
        rates = [
            float(row.get("fundingRate") or 0)
            for row in history
            if isinstance(row, dict)
        ]
        estimate = funding_estimate(rates, intervals.get(symbol, 8.0))
        bid = float(top.get("bidPrice") or 0)
        ask = float(top.get("askPrice") or 0)
        mid = (bid + ask) / 2.0
        legs[symbol] = {
            "symbol": symbol,
            "mark": float(premium.get("markPrice") or 0),
            "index": float(premium.get("indexPrice") or 0),
            "funding_interval_h": intervals.get(symbol, 8.0),
            "funding_ann": estimate["ann"],
            "funding_raw": estimate["raw_ann"],
            "funding_n": estimate["n"],
            "funding_note": estimate["note"],
            "quote_volume": float(ticker.get("quoteVolume") or 0),
            "spread_bp": ((ask - bid) / mid * 1e4) if mid > 0 and ask >= bid else None,
        }
    for code in TRADE_ORDER:
        marks[code] = (
            combine_legs(code, legs) if code in SLEEVE_LEGS else legs[SYMBOLS[code]]
        )
    _write(dest, marks)
    return marks


def load_ledger() -> Dict[str, Any]:
    if not os.path.exists(LEDGER_PATH):
        return new_ledger()
    with open(LEDGER_PATH, "r", encoding="utf-8") as handle:
        return json.load(handle)


def public_view(book: Dict[str, Any], ledger: Dict[str, Any]) -> Dict[str, Any]:
    days = []
    for row in ledger.get("days") or []:
        days.append(
            {
                "date": row.get("date"),
                "equity": row.get("equity"),
                "pnl": row.get("pnl"),
                "ret": row.get("ret"),
                "cum": row.get("cum"),
                "fee": row.get("fee"),
                "turnover": row.get("turnover"),
                "weights": row.get("weights"),
                "marks": row.get("marks"),
                "stance": row.get("stance"),
            }
        )
    payload = dict(book)
    payload["ledger"] = {
        "start_equity": ledger.get("start_equity"),
        "equity": ledger.get("equity"),
        "days": days[-400:],
    }
    for key, path in (("live", LIVE_PUBLIC), ("live_book", LIVE_BOOK_PUBLIC)):
        if os.path.exists(path):
            with open(path, "r", encoding="utf-8") as handle:
                payload[key] = json.load(handle)
    # 공개 규칙: 금액·잔고가 섞인 예전 형식이면 비율만 남긴다.
    book_view = payload.get("live_book")
    if isinstance(book_view, dict) and not book_view.get("public"):
        from engine.live_report import public_view as live_public_view

        payload["live_book"] = live_public_view(book_view)
    live_view = payload.get("live")
    if isinstance(live_view, dict) and "min_equity_usdt" in live_view:
        need = float(live_view.pop("min_equity_usdt") or 0)
        live_view.pop("wallet_ok", None)
        base = (
            float((book_view or {}).get("base") or 0)
            if isinstance(book_view, dict)
            else 0.0
        )
        live_view["base_need_ratio"] = (need / base) if base > 0 else None
        live_view["base_ok"] = (need <= base) if base > 0 else None
    return payload


def run(offline: bool) -> Dict[str, Any]:
    now = datetime.now(KST)
    asof = today_kst(now)
    sleeves = fetch_sleeves(asof, offline)
    marks = fetch_marks(asof, offline)
    book = build_book(
        sleeves,
        marks,
        asof,
        now.isoformat(timespec="minutes"),
        proxy=load_proxy(offline),
        track=build_track(offline),
        review=load_review(asof),
        market=market_hedge.load_levels(offline),
        rates=load_rates(offline),
    )
    mark_prices = {
        code: float((marks.get(code) or {}).get("mark") or 0)
        or float(
            next((c["etf_price"] for c in book["sleeves"] if c["code"] == code), 0) or 0
        )
        for code in TRADE_ORDER
    }
    ledger = load_ledger()
    apply_mark(ledger, asof, book["weights"], mark_prices, book["meta"]["stance"])
    book["meta"]["equity_paper"] = ledger.get("equity")
    view = public_view(book, ledger)
    _write(LEDGER_PATH, ledger)
    _write(os.path.join(SNAPSHOT_DIR, asof + ".json"), view)
    _write(PUBLIC_PATH, view)
    return view


def _pct(value: Any) -> str:
    if value is None:
        return "-"
    return "%+.1f%%" % (float(value) * 100)


def main() -> None:
    parser = argparse.ArgumentParser(description="dream-etf 일일 검토")
    parser.add_argument("--offline", action="store_true")
    args = parser.parse_args()
    view = run(args.offline)
    meta = view["meta"]
    print(meta["asof"], meta["stance"], meta["headline"])
    print(meta["summary"])
    print(
        "paper equity %.2f  gross %.1f%%  port vol %.1f%%  port mu %.2f%%"
        % (
            float(view["ledger"]["equity"]),
            meta["gross"] * 100,
            meta["port_vol"] * 100,
            meta["port_mu"] * 100,
        )
    )
    for card in view["sleeves"]:
        print(
            "%-4s 거래 %s  기각안 %s  반영 %.0f%%  IC %+.3f  %s"
            % (
                card["code"],
                _pct(card["weight"]),
                _pct(card["naive_weight"]),
                card["skill"] * 100,
                card["ic"],
                card["blocked"] or "보유",
            )
        )


if __name__ == "__main__":
    main()
