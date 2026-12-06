"""전망 실전 기록 채점.

매일 저장하는 사이트 원본(data/archive/날짜/코드.json)이 그날의 전망 기록이다. 따로 장부를 두지 않고
매번 전체 기록을 다시 채점한다. 실현 가격은 각 ETF 의 야후 일간 종가.

- 기간: 1주(5거래일)·1개월(21)·3개월(63)·6개월(126)·1년(252). 사이트 전망(6·12개월)을 같은 연율로 줄여 비교한다.
- 지표: 방향 적중, 편향(실현 − 전망), 80% 구간 적중(전망이 말한 불확실성이 맞는지), 4종 사이 순위 상관(IC).
- 매일 전망이라 표본이 겹친다. 서로 겹치지 않는 표본 수(n_eff)를 함께 낸다.
- 종합 판단(data/review)의 가감 배수도 같은 방식으로 채점한다.
"""
from __future__ import annotations

import json
import math
import os
import time
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple

from pipeline.config import SLEEVE_ORDER, YAHOO_PRICE
from pipeline.signals import annual_mu, implied_vol_ann, num

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ARCHIVE = os.path.join(ROOT, "data", "archive")
REVIEW_DIR = os.path.join(ROOT, "data", "review")
PRICE_CACHE = os.path.join(ROOT, "data", "track_prices.json")

HORIZONS = [(5, "1주"), (21, "1개월"), (63, "3개월"), (126, "6개월"), (252, "1년")]
Z80 = 1.2815515655446004


# ---------------------------------------------------------------- 가격
def _fetch_daily(symbol: str) -> Dict[str, float]:
    url = (
        "https://query1.finance.yahoo.com/v8/finance/chart/%s?range=2y&interval=1d"
        % urllib.parse.quote(symbol)
    )
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=30) as res:
        data = json.load(res)
    result = data["chart"]["result"][0]
    stamps = result.get("timestamp") or []
    closes = result["indicators"]["quote"][0].get("close") or []
    adj = ((result["indicators"].get("adjclose") or [{}])[0]).get("adjclose") or closes
    out: Dict[str, float] = {}
    for stamp, close in zip(stamps, adj):
        if close is None or close <= 0:
            continue
        # 미국 장 종가 날짜(뉴욕 기준)
        day = datetime.fromtimestamp(stamp - 5 * 3600, timezone.utc).strftime(
            "%Y-%m-%d"
        )
        out[day] = float(close)
    return out


def load_prices(
    offline: bool = False, max_age_hours: float = 6.0
) -> Dict[str, Dict[str, float]]:
    cached: Dict[str, Any] = {}
    if os.path.exists(PRICE_CACHE):
        with open(PRICE_CACHE, "r", encoding="utf-8") as handle:
            cached = json.load(handle)
        if (
            offline
            or time.time() - float(cached.get("fetched_ts") or 0) < max_age_hours * 3600
        ):
            return cached.get("prices") or {}
    if offline:
        return cached.get("prices") or {}
    try:
        prices = {code: _fetch_daily(YAHOO_PRICE.get(code, code)) for code in SLEEVE_ORDER}
    except Exception as exc:  # 네트워크 실패: 캐시로 계속
        print("실현 가격 다운로드 실패, 캐시 사용:", repr(exc)[:160])
        return cached.get("prices") or {}
    tmp = PRICE_CACHE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as handle:
        json.dump({"fetched_ts": time.time(), "prices": prices}, handle)
    os.replace(tmp, PRICE_CACHE)
    return prices


# ---------------------------------------------------------------- 전망 기록
def _horizon(sleeve: Dict[str, Any], months: int) -> Dict[str, Any]:
    for row in sleeve.get("horizons") or []:
        if int(row.get("h") or 0) == months:
            return row
    return {}


def forecast_rows() -> List[Dict[str, Any]]:
    """날짜별·상품별 전망 한 줄. 같은 분석일이 여러 날 저장됐으면 처음 것만(같은 전망을 두 번 세지 않는다)."""
    rows: List[Dict[str, Any]] = []
    if not os.path.isdir(ARCHIVE):
        return rows
    seen = set()
    for day in sorted(os.listdir(ARCHIVE)):
        folder = os.path.join(ARCHIVE, day)
        if not os.path.isdir(folder):
            continue
        for code in SLEEVE_ORDER:
            path = os.path.join(folder, code + ".json")
            if not os.path.exists(path):
                continue
            with open(path, "r", encoding="utf-8") as handle:
                sleeve = json.load(handle)
            meta = sleeve.get("meta") or {}
            analysis_date = str(meta.get("analysis_date") or meta.get("date") or day)[
                :10
            ]
            base_date = str(meta.get("price_date") or "")[:10]
            price = num(meta.get("price"))
            if not price or (code, analysis_date) in seen:
                continue
            seen.add((code, analysis_date))
            h6 = _horizon(sleeve, 6)
            h12 = _horizon(sleeve, 12)
            exp6 = num(h6.get("exp_return")) or 0.0
            exp12 = num(h12.get("exp_return")) or 0.0
            rows.append(
                {
                    "date": analysis_date,
                    "base_date": base_date,
                    "code": code,
                    "price": price,
                    "mu": annual_mu(exp6, exp12),
                    "exp6": exp6,
                    "exp12": exp12,
                    "vol": implied_vol_ann(price, h6),
                    "p10_6": num(h6.get("p10")),
                    "p90_6": num(h6.get("p90")),
                    "p10_12": num(h12.get("p10")),
                    "p90_12": num(h12.get("p90")),
                    "score": num((sleeve.get("analysis") or {}).get("industry_score")),
                }
            )
    return rows


def review_rows() -> Dict[Tuple[str, str], float]:
    """(날짜, 코드) → 종합 판단 배수."""
    out: Dict[Tuple[str, str], float] = {}
    if not os.path.isdir(REVIEW_DIR):
        return out
    for name in sorted(os.listdir(REVIEW_DIR)):
        if not (name[:4].isdigit() and name.endswith(".json")):
            continue
        try:
            with open(os.path.join(REVIEW_DIR, name), "r", encoding="utf-8") as handle:
                review = json.load(handle)
        except (OSError, ValueError):
            continue
        for code, row in (review.get("sleeves") or {}).items():
            mult = num((row or {}).get("multiplier"))
            if mult is not None:
                out[(name[:10], code)] = mult
    return out



def review_history(
    asof: str,
    prices: Dict[str, Dict[str, float]],
    limit: int = 10,
) -> List[Dict[str, Any]]:
    """최근 판단(asof 이전 limit 건)의 배수·이유와 그 뒤 지금까지의 실제 수익을 나란히.

    판단 날짜 직전 미국 종가 → 가장 최근 종가. 아직 기간이 짧아 노이즈가 크다(성적표가 아니라 되돌아보기용).
    상대 수익 = 그 상품 수익 − 일곱 상품 평균. 배수 > 1 이면 상대 수익 > 0 이 맞은 것.
    """
    if not os.path.isdir(REVIEW_DIR):
        return []
    names = sorted(
        n for n in os.listdir(REVIEW_DIR)
        if n[:4].isdigit() and n.endswith(".json") and n[:10] < asof
    )[-limit:]
    out: List[Dict[str, Any]] = []
    for name in reversed(names):
        try:
            with open(os.path.join(REVIEW_DIR, name), "r", encoding="utf-8") as handle:
                review = json.load(handle)
        except (OSError, ValueError):
            continue
        date = name[:10]
        real: Dict[str, Tuple[float, str, str]] = {}
        for code in SLEEVE_ORDER:
            series = prices.get(code) or {}
            days = sorted(series)
            start = _start_index(days, date)
            if start is None or start >= len(days) - 1:
                continue
            real[code] = (series[days[-1]] / series[days[start]] - 1.0, days[start], days[-1])
        # 일곱 상품 수익이 다 있어야 평균 대비 상대 수익을 낸다(일부만 있으면 평균이 왜곡된다)
        mean = (sum(v[0] for v in real.values()) / len(real)) if len(real) == len(SLEEVE_ORDER) else None
        rows: Dict[str, Any] = {}
        mults, rels, hits = [], [], []
        for code in SLEEVE_ORDER:
            row = (review.get("sleeves") or {}).get(code) or {}
            mult = num(row.get("multiplier"))
            item: Dict[str, Any] = {
                "multiplier": mult,
                "stance": row.get("stance"),
                "why": (row.get("why") or "")[:160],
                "our_view": (row.get("our_view") or "")[:160],
            }
            if code in real:
                ret, d0, d1 = real[code]
                item["real"] = round(ret, 4)
                item["from"], item["to"] = d0, d1
            if code in real and mean is not None:
                item["rel"] = round(real[code][0] - mean, 4)
                if mult is not None:
                    mults.append(mult)
                    rels.append(ret - mean)
                    if abs(mult - 1.0) >= 0.02:
                        call = (mult > 1.0) == (ret - mean > 0)
                        item["call"] = "맞음" if call else "틀림"
                        hits.append(call)
            rows[code] = item
        out.append(
            {
                "date": date,
                "headline": review.get("headline"),
                "days": (len([d for d in sorted((prices.get(SLEEVE_ORDER[0]) or {})) if d > date])),
                "rank_ic": _spearman(mults, rels),
                "calls": len(hits),
                "hit": (sum(1 for h in hits if h) / len(hits)) if hits else None,
                "sleeves": rows,
            }
        )
    return out


# ---------------------------------------------------------------- 채점
def _start_index(days: List[str], base: str) -> Optional[int]:
    """기준 종가 날짜(없으면 그 이전 마지막 거래일)의 위치."""
    found = None
    for index, day in enumerate(days):
        if day <= base:
            found = index
        else:
            break
    return found


def _spearman(left: List[float], right: List[float]) -> Optional[float]:
    count = len(left)
    if count < 3:
        return None

    def ranks(values: List[float]) -> List[float]:
        order = sorted(range(count), key=lambda i: values[i])
        out = [0.0] * count
        for rank, index in enumerate(order):
            out[index] = float(rank)
        return out

    a, b = ranks(left), ranks(right)
    ma, mb = sum(a) / count, sum(b) / count
    va = sum((x - ma) ** 2 for x in a)
    vb = sum((x - mb) ** 2 for x in b)
    if va <= 0 or vb <= 0:
        return None
    return sum((x - ma) * (y - mb) for x, y in zip(a, b)) / math.sqrt(va * vb)


def _n_eff(dates: List[str], days: int) -> int:
    """겹치지 않게(달력 기준 days*1.45일 이상 떨어진) 고른 표본 수."""
    count = 0
    last = None
    gap = days * 1.45
    for day in sorted(dates):
        stamp = datetime.strptime(day, "%Y-%m-%d")
        if last is None or (stamp - last).days >= gap:
            count += 1
            last = stamp
    return count


def evaluate(
    rows: List[Dict[str, Any]],
    prices: Dict[str, Dict[str, float]],
    reviews: Optional[Dict[Tuple[str, str], float]] = None,
) -> Dict[str, Any]:
    reviews = reviews or {}
    scored: List[Dict[str, Any]] = []
    pending = 0
    for row in rows:
        series = prices.get(row["code"]) or {}
        days = sorted(series)
        start = _start_index(days, row["base_date"] or row["date"])
        if start is None:
            continue
        p0 = series[days[start]]
        for horizon, _label in HORIZONS:
            end = start + horizon
            if end >= len(days):
                pending += 1
                continue
            real = series[days[end]] / p0 - 1.0
            exp = (1.0 + row["mu"]) ** (horizon / 252.0) - 1.0
            if horizon == 126 and row["p10_6"] and row["p90_6"]:
                lo, hi = (
                    row["p10_6"] / row["price"] - 1.0,
                    row["p90_6"] / row["price"] - 1.0,
                )
                exp = row["exp6"]
            elif horizon == 252 and row["p10_12"] and row["p90_12"]:
                lo, hi = (
                    row["p10_12"] / row["price"] - 1.0,
                    row["p90_12"] / row["price"] - 1.0,
                )
                exp = row["exp12"]
            elif row["vol"]:
                sigma = row["vol"] * math.sqrt(horizon / 252.0)
                drift = math.log(1.0 + exp)
                lo, hi = (
                    math.exp(drift - Z80 * sigma) - 1.0,
                    math.exp(drift + Z80 * sigma) - 1.0,
                )
            else:
                lo = hi = None
            scored.append(
                {
                    "date": row["date"],
                    "code": row["code"],
                    "h": horizon,
                    "real": real,
                    "exp": exp,
                    "in80": (lo is not None and lo <= real <= hi),
                    "has_band": lo is not None,
                    "score": row["score"],
                    "review": reviews.get((row["date"], row["code"])),
                }
            )

    by_code: Dict[str, Dict[str, Any]] = {}
    for code in SLEEVE_ORDER:
        by_code[code] = {}
        for horizon, label in HORIZONS:
            pts = [s for s in scored if s["code"] == code and s["h"] == horizon]
            by_code[code][str(horizon)] = _summary(pts, horizon, label)

    cross: Dict[str, Any] = {}
    review_cross: Dict[str, Any] = {}
    for horizon, label in HORIZONS:
        ics, review_ics, review_hits = [], [], []
        dates = sorted({s["date"] for s in scored if s["h"] == horizon})
        for day in dates:
            pts = [s for s in scored if s["h"] == horizon and s["date"] == day]
            ic = _spearman([s["exp"] for s in pts], [s["real"] for s in pts])
            if ic is not None:
                ics.append(ic)
            rv = [s for s in pts if s["review"] is not None]
            ric = _spearman([s["review"] for s in rv], [s["real"] for s in rv])
            if ric is not None:
                review_ics.append(ric)
            if len(rv) >= 2:
                mean_real = sum(s["real"] for s in rv) / len(rv)
                for s in rv:
                    if abs(s["review"] - 1.0) >= 0.02:
                        review_hits.append(
                            (s["review"] > 1.0) == (s["real"] > mean_real)
                        )
        cross[str(horizon)] = {
            "label": label,
            "n_dates": len(ics),
            "n_eff": _n_eff(dates, horizon) if ics else 0,
            "ic": (sum(ics) / len(ics)) if ics else None,
        }
        review_cross[str(horizon)] = {
            "label": label,
            "n_dates": len(review_ics),
            "ic": (sum(review_ics) / len(review_ics)) if review_ics else None,
            "n_calls": len(review_hits),
            "hit": (sum(1 for h in review_hits if h) / len(review_hits))
            if review_hits
            else None,
        }

    first = min((r["date"] for r in rows), default=None)
    return {
        "method": "사이트가 그날 낸 6·12개월 전망을 같은 연율로 줄여 1주~1년 실현 수익과 비교. 매일 전망이라 표본이 겹쳐 n_eff(겹치지 않는 표본 수)를 함께 본다.",
        "first_forecast": first,
        "n_forecasts": len(rows),
        "n_scored": len(scored),
        "n_pending": pending,
        "horizons": [{"h": h, "label": label} for h, label in HORIZONS],
        "by_code": by_code,
        "cross": cross,
        "review": review_cross,
    }


def _summary(pts: List[Dict[str, Any]], horizon: int, label: str) -> Dict[str, Any]:
    if not pts:
        return {"label": label, "n": 0, "n_eff": 0}
    n = len(pts)
    hits = [(p["real"] > 0) == (p["exp"] > 0) for p in pts if abs(p["exp"]) > 1e-9]
    band = [p["in80"] for p in pts if p["has_band"]]
    score_hits = [
        (p["real"] > 0) == (p["score"] > 0)
        for p in pts
        if p["score"] is not None and abs(p["score"]) > 1e-9
    ]
    return {
        "label": label,
        "n": n,
        "n_eff": _n_eff([p["date"] for p in pts], horizon),
        "hit": (sum(1 for h in hits if h) / len(hits)) if hits else None,
        "bias": sum(p["real"] - p["exp"] for p in pts) / n,
        "mean_exp": sum(p["exp"] for p in pts) / n,
        "mean_real": sum(p["real"] for p in pts) / n,
        "cover80": (sum(1 for b in band if b) / len(band)) if band else None,
        "score_hit": (sum(1 for h in score_hits if h) / len(score_hits))
        if score_hits
        else None,
    }


def build_track(offline: bool = False) -> Dict[str, Any]:
    rows = forecast_rows()
    prices = load_prices(offline)
    return evaluate(rows, prices, review_rows())
