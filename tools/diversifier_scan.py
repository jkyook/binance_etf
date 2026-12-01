"""바이낸스 트래디파이 무기한 중 현 포트폴리오(DRAM·ARTY·XBI·TMF)에 분산 효과를 줄 후보를 찾는다.

기초 ETF 월간 수익(야후 수정종가)과 각 분석 사이트의 history_basket 을 같은 달로 맞춰
36개월·10년 상관, 변동성, 하락장 동행, 위험균등으로 넣었을 때의 변동성 감소를 잰다.
바이낸스 쪽은 24시간 거래대금·30일 펀딩·호가 스프레드를 함께 본다. 공개 API만 쓴다.

    python3 tools/diversifier_scan.py            # 표 출력 + data/research/diversifiers.json
"""
from __future__ import annotations

import json
import math
import os
import sys
import time
import urllib.request
from typing import Dict, List, Optional, Tuple

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from pipeline.config import EQUITY_SLEEVES, SLEEVE_ORDER, SOURCES  # noqa: E402
from pipeline.risk import equal_risk_weights, month_levels  # noqa: E402

FAPI = "https://fapi.binance.com"
UA = {"User-Agent": "Mozilla/5.0 (dream-etf diversifier scan)"}

# 바이낸스 심볼 → (야후 티커, 분류, 설명). 레버리지·인버스는 장기 보유 시 감가가 커서 참고로만 둔다.
CANDIDATES: Dict[str, Tuple[str, str, str]] = {
    "SPY": ("SPY", "미국 주식", "S&P 500"),
    "QQQ": ("QQQ", "미국 주식", "나스닥 100"),
    "IWM": ("IWM", "미국 주식", "러셀 2000 소형주"),
    "SMH": ("SMH", "섹터", "반도체 (VanEck)"),
    "SOXX": ("SOXX", "섹터", "반도체 (iShares)"),
    "IGV": ("IGV", "섹터", "소프트웨어"),
    "XLE": ("XLE", "섹터", "미국 에너지"),
    "GDX": ("GDX", "원자재 주식", "금광주"),
    "URNM": ("URNM", "원자재 주식", "우라늄 광산"),
    "EWJ": ("EWJ", "국가", "일본"),
    "EWY": ("EWY", "국가", "한국"),
    "EWT": ("EWT", "국가", "대만"),
    "EWZ": ("EWZ", "국가", "브라질"),
    "EWZS": ("EWZS", "국가", "브라질 소형주"),
    "EIDO": ("EIDO", "국가", "인도네시아"),
    "KODEX200": ("069500.KS", "국가", "코스피 200 (KODEX 200)"),
    "IBIT": ("BTC-USD", "디지털 자산", "비트코인 현물 (BTC로 대체)"),
    "TBT": ("TBT", "채권(인버스 2배)", "미 장기채 -2배"),
    "UVXY": ("UVXY", "변동성(레버리지)", "VIX 선물 1.5배"),
    "XAU": ("GC=F", "원자재(ETF 아님)", "금"),
    "XAG": ("SI=F", "원자재(ETF 아님)", "은"),
    "COPPER": ("HG=F", "원자재(ETF 아님)", "구리"),
    "CL": ("CL=F", "원자재(ETF 아님)", "WTI 원유"),
}
LEVERED = {"TBT", "UVXY"}
LOOK = 36
LONG = 120


def get_json(url: str, tries: int = 3):
    for i in range(tries):
        try:
            req = urllib.request.Request(url, headers=UA)
            with urllib.request.urlopen(req, timeout=20) as resp:
                return json.loads(resp.read().decode("utf-8"))
        except Exception:
            if i == tries - 1:
                raise
            time.sleep(1.5)


def yahoo_monthly(ticker: str) -> Dict[str, float]:
    url = (
        "https://query1.finance.yahoo.com/v8/finance/chart/%s?range=20y&interval=1mo"
        "&includeAdjustedClose=true" % urllib.request.quote(ticker)
    )
    res = get_json(url)["chart"]["result"][0]
    stamps = res.get("timestamp") or []
    ind = res["indicators"]
    closes = (ind.get("adjclose") or [{}])[0].get("adjclose") or ind["quote"][0][
        "close"
    ]
    out: Dict[str, float] = {}
    for ts, value in zip(stamps, closes):
        if value is None or value <= 0:
            continue
        out[time.strftime("%Y-%m", time.gmtime(ts + 86400 * 3))] = float(value)
    # 마지막 행은 진행 중인 달이라 월말 바스켓과 맞지 않는다.
    this_month = time.strftime("%Y-%m", time.gmtime())
    out.pop(this_month, None)
    return out


def returns(levels: Dict[str, float], months: List[str]) -> List[float]:
    return [levels[b] / levels[a] - 1.0 for a, b in zip(months, months[1:])]


def mean(xs: List[float]) -> float:
    return sum(xs) / len(xs)


def stdev(xs: List[float]) -> float:
    m = mean(xs)
    return math.sqrt(sum((x - m) ** 2 for x in xs) / (len(xs) - 1))


def corr(a: List[float], b: List[float]) -> float:
    ma, mb = mean(a), mean(b)
    cov = sum((x - ma) * (y - mb) for x, y in zip(a, b))
    va = sum((x - ma) ** 2 for x in a)
    vb = sum((y - mb) ** 2 for y in b)
    return cov / math.sqrt(va * vb) if va > 0 and vb > 0 else float("nan")


def port_vol(weights: List[float], vols: List[float], cmat: List[List[float]]) -> float:
    total = 0.0
    for i, wi in enumerate(weights):
        for j, wj in enumerate(weights):
            total += wi * wj * vols[i] * vols[j] * cmat[i][j]
    return math.sqrt(max(total, 0.0))


def erc_vol(series: List[List[float]]) -> Tuple[float, List[float]]:
    """월수익 목록들로 위험균등 비중과 그 연 변동성."""
    vols = [stdev(s) * math.sqrt(12) for s in series]
    n = len(series)
    cmat = [
        [1.0 if i == j else corr(series[i], series[j]) for j in range(n)]
        for i in range(n)
    ]
    keys = [str(i) for i in range(n)]
    got = equal_risk_weights(
        {k: vols[i] for i, k in enumerate(keys)},
        {a: {b: cmat[i][j] for j, b in enumerate(keys)} for i, a in enumerate(keys)},
        codes=keys,
    )
    weights = [got[k] for k in keys]
    total = sum(weights) or 1.0
    weights = [w / total for w in weights]
    return port_vol(weights, vols, cmat), weights


def binance_market() -> Dict[str, Dict[str, float]]:
    tick = {t["symbol"]: t for t in get_json(FAPI + "/fapi/v1/ticker/24hr")}
    book = {t["symbol"]: t for t in get_json(FAPI + "/fapi/v1/ticker/bookTicker")}
    info = {r["symbol"]: r for r in get_json(FAPI + "/fapi/v1/fundingInfo")}
    out: Dict[str, Dict[str, float]] = {}
    for code in CANDIDATES:
        sym = code + "USDT"
        if sym not in tick:
            continue
        bid = float(book.get(sym, {}).get("bidPrice") or 0)
        ask = float(book.get(sym, {}).get("askPrice") or 0)
        mid = (bid + ask) / 2 if bid and ask else 0.0
        start = int((time.time() - 30 * 86400) * 1000)
        rates = get_json(
            FAPI
            + "/fapi/v1/fundingRate?symbol=%s&startTime=%d&limit=1000" % (sym, start)
        )
        hours = float(info.get(sym, {}).get("fundingIntervalHours") or 8)
        fund = (
            mean([float(r["fundingRate"]) for r in rates]) * (24 / hours) * 365
            if rates
            else 0.0
        )
        out[code] = {
            "quote_volume": float(tick[sym]["quoteVolume"]),
            "spread_bp": (ask - bid) / mid * 1e4 if mid else float("nan"),
            "funding_ann": fund,
            "funding_n": len(rates),
        }
    return out


def main() -> None:
    sleeves = {}
    for code in SLEEVE_ORDER:
        sleeves[code] = month_levels(get_json(SOURCES[code]))
    market = binance_market()
    rows = []
    for code, (ticker, kind, label) in CANDIDATES.items():
        try:
            levels = yahoo_monthly(ticker)
        except Exception as exc:  # 야후가 없는 티커는 건너뛴다
            print("skip", code, exc)
            continue
        common = sorted(set(levels).intersection(*[set(v) for v in sleeves.values()]))
        if len(common) < LOOK + 1:
            print("skip", code, "months", len(common))
            continue
        row = {
            "code": code,
            "ticker": ticker,
            "kind": kind,
            "label": label,
            "levered": code in LEVERED,
        }
        for name, look in (("36m", LOOK), ("10y", LONG)):
            months = common[-(look + 1) :]
            cand = returns(levels, months)
            eq = [returns(sleeves[c], months) for c in EQUITY_SLEEVES]
            basket = [mean(list(x)) for x in zip(*eq)]
            row["corr_basket_" + name] = corr(cand, basket)
            row["n_" + name] = len(cand)
            if name == "36m":
                row["vol"] = stdev(cand) * math.sqrt(12)
                row["ann_return"] = (levels[months[-1]] / levels[months[0]]) ** (
                    12 / len(cand)
                ) - 1
                for c in SLEEVE_ORDER:
                    row["corr_" + c] = corr(cand, returns(sleeves[c], months))
                down = [i for i, x in enumerate(basket) if x < 0]
                row["down_months"] = len(down)
                row["down_avg"] = (
                    mean([cand[i] for i in down]) if down else float("nan")
                )
                row["basket_down_avg"] = (
                    mean([basket[i] for i in down]) if down else float("nan")
                )
                base_vol, _ = erc_vol(eq)
                new_vol, weights = erc_vol(eq + [cand])
                row["erc_vol_before"] = base_vol
                row["erc_vol_after"] = new_vol
                row["erc_weight"] = weights[-1]
        row.update(market.get(code, {}))
        rows.append(row)

    rows.sort(key=lambda r: r["erc_vol_after"] - r["erc_vol_before"])
    print("기준: 주식 3종(DRAM·ARTY·XBI) 위험균등, 최근 %d개월. 변동성 감소가 클수록 분산 효과가 큼." % LOOK)
    head = "%-9s %-12s %6s %6s %6s %6s %6s %7s %6s %9s %6s %7s" % (
        "code",
        "kind",
        "corr36",
        "corr10y",
        "vol",
        "dVol",
        "w_erc",
        "down",
        "TMF",
        "vol24h$M",
        "sprbp",
        "fund",
    )
    print(head)
    for r in rows:
        print(
            "%-9s %-12s %6.2f %6.2f %5.0f%% %+5.1f%% %5.0f%% %+6.1f%% %6.2f %9.1f %6.1f %+6.1f%%"
            % (
                r["code"],
                r["kind"][:12],
                r["corr_basket_36m"],
                r["corr_basket_10y"],
                r["vol"] * 100,
                (r["erc_vol_after"] - r["erc_vol_before"]) * 100,
                r["erc_weight"] * 100,
                r["down_avg"] * 100,
                r["corr_TMF"],
                r.get("quote_volume", float("nan")) / 1e6,
                r.get("spread_bp", float("nan")),
                r.get("funding_ann", float("nan")) * 100,
            )
        )
    out = os.path.join(ROOT, "data", "research")
    os.makedirs(out, exist_ok=True)
    with open(os.path.join(out, "diversifiers.json"), "w", encoding="utf-8") as fh:
        json.dump(
            {
                "generated_at": time.strftime("%Y-%m-%d %H:%M"),
                "look": LOOK,
                "rows": rows,
            },
            fh,
            ensure_ascii=False,
            indent=1,
        )


if __name__ == "__main__":
    main()
