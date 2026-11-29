"""dream-etf 배분.

네 사이트의 점예측을 그대로 사지 않는다. 각 사이트가 공개한 표본외 IC,
구간 적중, 수준 편향, 실전 채점 건수로 기대를 깎고, 연 2% 문턱과
변동성 한도를 넘긴 뒤에만 바이낸스 선물 비중을 둔다.
"""
from __future__ import annotations

import math
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

KST = timezone(timedelta(hours=9))

SLEEVE_ORDER = ["DRAM", "ARTY", "XBI", "TMF"]

SOURCES = {
    "DRAM": "https://dream-dram.vercel.app/data/latest.json",
    "ARTY": "https://dream-arty.vercel.app/data/latest.json",
    "XBI": "https://dream-xbi.vercel.app/data/latest.json",
    "TMF": "https://dream-tmf.vercel.app/data/latest.json",
}
PAGES = {
    "DRAM": "https://dream-dram.vercel.app/",
    "ARTY": "https://dream-arty.vercel.app/",
    "XBI": "https://dream-xbi.vercel.app/",
    "TMF": "https://dream-tmf.vercel.app/",
}
SYMBOLS = {
    "DRAM": "DRAMUSDT",
    "ARTY": "ARTYUSDT",
    "XBI": "XBIUSDT",
    "TMF": "TMFUSDT",
}

# TMF 는 상품 안에 이미 약 3배 레버리지가 있다. 6~12개월 근거로 숏을 열지 않는다.
ALLOW_SHORT = {"DRAM": False, "ARTY": False, "XBI": False, "TMF": False}

# 상장 기간이 짧아 실현 상관을 추정하지 않는다. 위험 한도용 보수적 가정.
CORR = {
    "DRAM": {"DRAM": 1.0, "ARTY": 0.72, "XBI": 0.32, "TMF": -0.25},
    "ARTY": {"DRAM": 0.72, "ARTY": 1.0, "XBI": 0.38, "TMF": -0.28},
    "XBI": {"DRAM": 0.32, "ARTY": 0.38, "XBI": 1.0, "TMF": -0.12},
    "TMF": {"DRAM": -0.25, "ARTY": -0.28, "XBI": -0.12, "TMF": 1.0},
}

HURDLE_ANN = 0.02
KELLY = 0.20
MAX_WEIGHT = 0.25
GROSS_CAP = 0.60
TARGET_VOL = 0.10
LIVE_FULL_N = 20
FEE_ONE_WAY = 0.0004  # 테이커 4bp. 왕복은 리밸런스 때 변동분만큼.
STALE_DAYS = 3
DUST = 0.005


def today_kst(now: Optional[datetime] = None) -> str:
    current = now or datetime.now(KST)
    if current.tzinfo is None:
        current = current.replace(tzinfo=KST)
    return current.astimezone(KST).date().isoformat()


def _f(value: Any) -> Optional[float]:
    if value is None or isinstance(value, bool):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    if math.isnan(number) or math.isinf(number):
        return None
    return number


def _horizon(sleeve: Dict[str, Any], months: int) -> Dict[str, Any]:
    for row in sleeve.get("horizons") or []:
        if int(row.get("h") or 0) == months:
            return row
    return {}


def _ensemble(sleeve: Dict[str, Any], months: str) -> Dict[str, Any]:
    ens = (sleeve.get("model") or {}).get("ensemble") or {}
    row = ens.get(months)
    if row is None:
        row = ens.get(int(months))
    return row if isinstance(row, dict) else {}


def _backtest_model(sleeve: Dict[str, Any], months: int) -> Dict[str, Any]:
    for row in (sleeve.get("backtest") or {}).get("by_horizon") or []:
        if int(row.get("m") or 0) == months:
            model = row.get("model") or {}
            return model if isinstance(model, dict) else {}
    return {}


def implied_vol_ann(price: float, horizon6: Dict[str, Any]) -> Optional[float]:
    """6개월 10~90% 가격 폭을 연 변동성으로 바꾼다."""
    p10 = _f(horizon6.get("p10"))
    p90 = _f(horizon6.get("p90"))
    if price <= 0 or p10 is None or p90 is None or p10 <= 0 or p90 <= p10:
        return None
    sigma_6m = (math.log(p90) - math.log(p10)) / (2 * 1.28155156554)
    if sigma_6m <= 0:
        return None
    return sigma_6m * math.sqrt(2.0)


def annual_mu(exp6: float, exp12: float) -> float:
    """6개월 수익을 복리로 연율화한 뒤 12개월 기대와 섞는다.

    선물 장부는 5년 기대수익을 버티지 못한다. 가까운 시계에 더 둔다.
    """
    mu6 = (1.0 + exp6) ** 2 - 1.0
    return 0.65 * mu6 + 0.35 * exp12


def skill_of(sleeve: Dict[str, Any]) -> Dict[str, Any]:
    notes: List[str] = []
    e12 = _ensemble(sleeve, "12")
    e6 = _ensemble(sleeve, "6")
    ic = _f(e12.get("ic_ens"))
    ic_src = "12개월 앙상블 IC"
    if ic is None:
        ic = _f(e6.get("ic_ens"))
        ic_src = "6개월 앙상블 IC"
    w_prior = _f(e12.get("w_prior"))
    if w_prior is None:
        w_prior = _f(e6.get("w_prior"))

    if ic is None:
        ic = 0.0
        if w_prior is not None and w_prior >= 0.99:
            notes.append("앙상블이 타이밍 비중을 0으로 두고 장기 사전값만 썼습니다. 예측력 점수를 0으로 둡니다.")
        else:
            notes.append("공개된 앙상블 IC가 없어 예측력 점수를 0으로 둡니다.")
        skill = 0.0
    elif ic <= 0:
        notes.append(
            "%s가 %+.3f입니다. 사이트 자신의 규칙(IC가 0 이하면 신호 가중 0)을 따릅니다." % (ic_src, ic)
        )
        skill = 0.0
    else:
        skill = min(0.35, ic / 0.20)
        notes.append("%s %+.3f입니다. 0.20을 만점으로 보고 반영 비율은 0.35를 넘지 않습니다." % (ic_src, ic))

    pred = _f(e12.get("oos_mean_pred_ann"))
    real = _f(e12.get("oos_mean_real_ann"))
    if pred is None or real is None:
        pred = _f(e6.get("oos_mean_pred_ann"))
        real = _f(e6.get("oos_mean_real_ann"))
    if pred is not None and real is not None and skill > 0:
        if pred * real < 0 and abs(pred - real) >= 0.05:
            skill *= 0.25
            notes.append(
                "표본외 평균 예측 %+.1f%%와 실현 %+.1f%%의 부호가 다릅니다. 반영 비율을 4분의 1로 줄입니다."
                % (pred * 100, real * 100)
            )
        elif abs(pred - real) >= 0.08:
            skill *= 0.5
            notes.append(
                "표본외 평균 예측 %+.1f%%와 실현 %+.1f%%가 8%%p 이상 벌어집니다. 반영 비율을 반으로 줄입니다."
                % (pred * 100, real * 100)
            )

    bt = _backtest_model(sleeve, 12)
    cover = _f(bt.get("cover80"))
    bias = _f(bt.get("bias"))
    direction = _f(bt.get("dir_hit"))
    bt_ic = _f(bt.get("ic"))
    if skill > 0 and cover is not None:
        gap = abs(cover - 0.80)
        if gap > 0.10:
            skill *= 0.5
            notes.append(
                "12개월 80%% 구간 적중률이 %.0f%%로, 잘 맞는 구간(약 80%%)에서 멀리 있습니다." % (cover * 100)
            )
        elif gap > 0.05:
            skill *= 0.75
            notes.append("12개월 80%% 구간 적중률이 %.0f%%입니다. 보정 페널티를 적용합니다." % (cover * 100))
    if skill > 0 and bias is not None and abs(bias) >= 0.05:
        skill *= 0.7
        notes.append("12개월 예측 편향이 %+.1f%%p입니다. 반영 비율을 0.7배로 줄입니다." % (bias * 100))
    if (
        direction is not None
        and bt_ic is not None
        and direction >= 0.60
        and bt_ic <= 0.05
    ):
        notes.append(
            "방향 적중 %.0f%%는 높아 보이지만 백테스트 IC는 %+.3f입니다. 적중률만으로 비중을 키우지 않습니다."
            % (direction * 100, bt_ic)
        )

    n_eval = int(((sleeve.get("track_record") or {}).get("n_evaluated") or 0))
    if n_eval < LIVE_FULL_N:
        before = skill
        skill *= 0.5
        if before > 0:
            notes.append(
                "실전 채점이 %d건입니다. %d건이 쌓이기 전에는 반영 비율을 한 번 더 반으로 줄입니다."
                % (n_eval, LIVE_FULL_N)
            )
        else:
            notes.append(
                "실전 채점이 %d건이라, IC가 나중에 플러스가 되어도 당장은 반만 반영하는 규칙이 걸려 있습니다." % n_eval
            )

    return {
        "ic": ic,
        "skill": skill,
        "n_evaluated": n_eval,
        "cover80": cover,
        "bias": bias,
        "dir_hit": direction,
        "oos_pred": pred,
        "oos_real": real,
        "w_prior": w_prior,
        "notes": notes,
    }


def port_vol(weights: Dict[str, float], vols: Dict[str, float]) -> float:
    variance = 0.0
    for left in SLEEVE_ORDER:
        for right in SLEEVE_ORDER:
            variance += (
                weights.get(left, 0.0)
                * weights.get(right, 0.0)
                * vols.get(left, 0.0)
                * vols.get(right, 0.0)
                * CORR[left][right]
            )
    if variance <= 0:
        variance = sum(
            (weights.get(k, 0.0) * vols.get(k, 0.0)) ** 2 for k in SLEEVE_ORDER
        )
    return math.sqrt(max(variance, 0.0))


def scale_weights(
    weights: Dict[str, float], vols: Dict[str, float]
) -> Dict[str, float]:
    scaled = {}
    for key in SLEEVE_ORDER:
        value = weights.get(key, 0.0)
        scaled[key] = max(-MAX_WEIGHT, min(MAX_WEIGHT, value))
    gross = sum(abs(value) for value in scaled.values())
    if gross > GROSS_CAP and gross > 0:
        factor = GROSS_CAP / gross
        scaled = {key: value * factor for key, value in scaled.items()}
    vol = port_vol(scaled, vols)
    if vol > TARGET_VOL and vol > 0:
        factor = TARGET_VOL / vol
        scaled = {key: value * factor for key, value in scaled.items()}
    return {key: (0.0 if abs(value) < DUST else value) for key, value in scaled.items()}


def _vol_of(sleeve: Dict[str, Any], price: float, horizon6: Dict[str, Any]) -> float:
    basket = sleeve.get("basket") or {}
    vol_basket = _f(basket.get("vol_ann"))
    vol_implied = implied_vol_ann(price, horizon6)
    candidates = [
        value
        for value in (vol_basket, vol_implied, 0.25)
        if value is not None and value > 0
    ]
    return min(0.80, max(candidates))


def _prepare(code: str, sleeve: Dict[str, Any], asof: str) -> Dict[str, Any]:
    meta = sleeve.get("meta") or {}
    analysis = sleeve.get("analysis") or {}
    h6 = _horizon(sleeve, 6)
    h12 = _horizon(sleeve, 12)
    price = _f(meta.get("price")) or 0.0
    exp6 = _f(h6.get("exp_return")) or 0.0
    exp12 = _f(h12.get("exp_return")) or 0.0
    mu_raw = annual_mu(exp6, exp12)
    sk = skill_of(sleeve)
    vol = _vol_of(sleeve, price, h6)
    date = str(meta.get("date") or meta.get("analysis_date") or "")
    stale = False
    if date:
        try:
            age = datetime.strptime(asof, "%Y-%m-%d") - datetime.strptime(
                date[:10], "%Y-%m-%d"
            )
            stale = age.days > STALE_DAYS
        except ValueError:
            stale = True
    elif not sleeve.get("horizons"):
        stale = True
    cycle = (sleeve.get("basket") or {}).get("cycle") or {}
    return {
        "code": code,
        "name": meta.get("etf_name") or code,
        "page": PAGES[code],
        "symbol": SYMBOLS[code],
        "headline": analysis.get("headline") or "",
        "regime": analysis.get("regime")
        or (cycle.get("phase") if isinstance(cycle, dict) else "")
        or "",
        "summary": analysis.get("summary") or "",
        "industry_score": _f(analysis.get("industry_score")),
        "asof": date[:10],
        "stale": stale,
        "etf_price": price,
        "exp6": exp6,
        "exp12": exp12,
        "prob_up_6": _f(h6.get("prob_up")),
        "prob_loss30_6": _f(h6.get("prob_loss_30")),
        "prob_dd50_6": _f(h6.get("prob_dd_50")),
        "mu_raw": mu_raw,
        "vol": vol,
        "allow_short": bool(ALLOW_SHORT.get(code, False)),
        "skill_detail": sk,
    }


def _gate(row: Dict[str, Any], mu: float, hurdle: float) -> Optional[str]:
    if row["stale"]:
        return "분석일이 3일을 넘겨 비중을 0으로 둡니다."
    if row["skill_detail"]["skill"] <= 0 or abs(mu) < 1e-12:
        return "표본외 예측력을 인정하지 않아 비중을 0으로 둡니다."
    if abs(mu) < hurdle:
        return "깎은 연 기대 %.2f%%가 문턱 %.0f%%보다 작아 비중을 0으로 둡니다." % (
            mu * 100,
            hurdle * 100,
        )
    if mu < 0 and not row["allow_short"]:
        return "숏은 열지 않습니다. 3배 상품의 갭과 변동성 손실에 비해 근거가 부족합니다."
    dd = row.get("prob_dd50_6")
    if mu > 0 and dd is not None and dd >= 0.08:
        return None
    return None


def _raw_weight(mu: float, vol: float, allow_short: bool) -> float:
    if vol <= 0 or mu == 0:
        return 0.0
    weight = (mu / (vol * vol)) * KELLY
    if weight < 0 and not allow_short:
        return 0.0
    cap = MAX_WEIGHT if weight > 0 else 0.15
    return max(-cap, min(MAX_WEIGHT, weight))


def build_book(
    sleeves: Dict[str, Dict[str, Any]],
    marks: Dict[str, Dict[str, Any]],
    asof: str,
    generated_at: str,
) -> Dict[str, Any]:
    prepared = [_prepare(code, sleeves[code], asof) for code in SLEEVE_ORDER]
    vols = {row["code"]: row["vol"] for row in prepared}

    traded_raw: Dict[str, float] = {}
    naive_raw: Dict[str, float] = {}
    cards: List[Dict[str, Any]] = []
    for row in prepared:
        code = row["code"]
        mark = marks.get(code) or {}
        funding = _f(mark.get("funding_ann")) or 0.0
        hurdle = HURDLE_ANN + max(0.0, funding)
        mu = row["mu_raw"] * row["skill_detail"]["skill"]
        # 6개월 안에 -50% 경로 확률이 높으면 롱 기대를 한 번 더 깎는다.
        dd = row.get("prob_dd50_6")
        if mu > 0 and dd is not None and dd >= 0.08:
            mu *= 0.5
            row["skill_detail"]["notes"].append(
                "6개월 안에 고점 대비 -50%% 경로 확률이 %.0f%%라 롱 기대를 반으로 줄입니다." % (dd * 100)
            )
        blocked = _gate(row, mu, hurdle)
        weight_raw = 0.0 if blocked else _raw_weight(mu, row["vol"], row["allow_short"])
        if blocked is None and weight_raw == 0.0 and mu < 0:
            blocked = "숏은 열지 않습니다."
        traded_raw[code] = weight_raw
        # 기각된 안은 점예측을 그대로 믿을 때의 부호와 크기다. 거래하지 않는다.
        naive_mu = row["mu_raw"]
        if row["stale"]:
            naive_mu = 0.0
        naive_raw[code] = _raw_weight(naive_mu, row["vol"], True)
        basis = None
        mark_price = _f(mark.get("mark"))
        if mark_price and row["etf_price"]:
            basis = mark_price / row["etf_price"] - 1.0
        cards.append(
            {
                "code": code,
                "name": row["name"],
                "page": row["page"],
                "symbol": row["symbol"],
                "headline": row["headline"],
                "regime": row["regime"],
                "summary": row["summary"],
                "asof": row["asof"],
                "stale": row["stale"],
                "etf_price": row["etf_price"],
                "mark": mark_price,
                "basis": basis,
                "funding_ann": funding,
                "exp6": row["exp6"],
                "exp12": row["exp12"],
                "prob_up_6": row["prob_up_6"],
                "prob_loss30_6": row["prob_loss30_6"],
                "prob_dd50_6": row["prob_dd50_6"],
                "mu_raw": row["mu_raw"],
                "mu": mu,
                "hurdle": hurdle,
                "vol": row["vol"],
                "skill": row["skill_detail"]["skill"],
                "ic": row["skill_detail"]["ic"],
                "n_evaluated": row["skill_detail"]["n_evaluated"],
                "cover80": row["skill_detail"]["cover80"],
                "bias": row["skill_detail"]["bias"],
                "notes": row["skill_detail"]["notes"],
                "blocked": blocked,
                "industry_score": row["industry_score"],
            }
        )

    weights = scale_weights(traded_raw, vols)
    naive = scale_weights(naive_raw, vols)
    for card in cards:
        card["weight"] = weights[card["code"]]
        card["naive_weight"] = naive[card["code"]]
        card["text"] = _blurb(card)

    gross = sum(abs(weights[k]) for k in SLEEVE_ORDER)
    net = sum(weights[k] for k in SLEEVE_ORDER)
    pvol = port_vol(weights, vols)
    mu_port = sum(
        weights[k] * next(c["mu"] for c in cards if c["code"] == k)
        for k in SLEEVE_ORDER
    )
    stance, headline, summary = _stance(gross, cards)
    return {
        "meta": {
            "book": "dream-etf",
            "project": "binance_etf",
            "generated_at": generated_at,
            "asof": asof,
            "mode": "paper",
            "stance": stance,
            "headline": headline,
            "summary": summary,
            "gross": gross,
            "net": net,
            "port_vol": pvol,
            "port_mu": mu_port,
            "target_vol": TARGET_VOL,
            "gross_cap": GROSS_CAP,
            "hurdle_ann": HURDLE_ANN,
            "max_weight": MAX_WEIGHT,
            "fee_one_way": FEE_ONE_WAY,
        },
        "weights": weights,
        "naive_weights": naive,
        "sleeves": cards,
        "rules": RULES,
    }


RULES = [
    "거래 대상은 바이낸스 USD-M 트래디파이 무기한 DRAMUSDT, ARTYUSDT, XBIUSDT, TMFUSDT 뿐입니다.",
    "6개월 기대는 복리로 연율화하고 12개월 기대와 65:35로 섞습니다. 3년·5년 수치는 보유 이유로 쓰지 않습니다.",
    "앙상블 IC가 0 이하면 그 슬리브의 타이밍 신호는 버립니다. 사이트 파이프라인과 같은 규칙입니다.",
    "IC가 플러스여도 반영 비율은 0.35를 넘지 않고, 예측 수준이 실현과 어긋나면 더 깎습니다.",
    "실전 채점이 20건 미만이면 반영 비율을 반으로 줄입니다. 지금은 네 사이트 모두 채점 전입니다.",
    "깎은 연 기대가 2%(펀딩이 양수면 그 비용까지)를 넘지 못하면 거래하지 않습니다.",
    "숏은 열지 않습니다. TMF는 상품 자체가 약 3배라 작은 음수 기대로 숏을 정당화하지 않습니다.",
    "개별 비중 25%, 총노출 60%, 포트폴리오 예상 변동성 연 10%를 넘기면 비율대로 줄입니다.",
    "업황 점수와 사이클 문장은 화면에만 둡니다. IC가 없는 신호를 살리지는 않습니다.",
    "기각된 점예측 추종 비중은 비교용입니다. 주문으로 나가지 않습니다.",
]


def _blurb(card: Dict[str, Any]) -> str:
    parts = []
    if card["headline"]:
        parts.append(card["headline"])
    parts.append(
        "6개월 기대 %+.1f%%, 12개월 기대 %+.1f%%를 연 %+.1f%%로 환산했습니다."
        % (card["exp6"] * 100, card["exp12"] * 100, card["mu_raw"] * 100)
    )
    parts.append("변동성은 연 %.0f%%로 봅니다." % (card["vol"] * 100))
    parts.extend(card["notes"])
    if card["blocked"]:
        parts.append(card["blocked"])
    else:
        parts.append("목표 비중은 %+.1f%%입니다." % (card["weight"] * 100))
    if card["basis"] is not None and abs(card["basis"]) >= 0.01:
        parts.append("바이낸스 마크가 ETF 가격 대비 %+.2f%%입니다." % (card["basis"] * 100))
    return " ".join(parts)


def _stance(gross: float, cards: List[Dict[str, Any]]) -> tuple:
    fresh = [c["code"] for c in cards if not c["stale"]]
    if len(fresh) < len(cards):
        missing = [c["code"] for c in cards if c["stale"]]
        return (
            "관망",
            "오래되거나 비어 있는 분석이 있어 현금을 유지합니다",
            "%s 분석이 3일을 넘겼거나 비어 있습니다. 그 상태로는 비중을 두지 않습니다." % ", ".join(missing),
        )
    if gross < 0.02:
        return (
            "관망",
            "현금을 유지합니다",
            "네 곳의 전망을 표본외 성적과 거래 비용으로 깎으면, 오늘 선물 포지션을 열 근거가 남지 않습니다. "
            "점예측만 따라간 비교 비중은 아래에 따로 두었고 주문하지 않습니다.",
        )
    return (
        "운용",
        "문턱을 넘긴 슬리브만 소액으로 둡니다",
        "반영 비율과 연 2% 문턱을 통과한 기대만 변동성 한도 안에서 보유합니다. 나머지는 현금입니다.",
    )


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
) -> Dict[str, Any]:
    """전일 명목(마크 반영)으로 손익을 잡고, 오늘 목표 비중으로 바꿀 때 수수료를 뺍니다.

    같은 날짜를 다시 돌리면 그날 행을 교체합니다.
    """
    days: List[Dict[str, Any]] = ledger.setdefault("days", [])
    if days and days[-1].get("date") == asof:
        days.pop()
    start = float(ledger.get("start_equity") or 10000.0)
    prev = days[-1] if days else None
    clean_marks = {k: float(marks[k]) for k in SLEEVE_ORDER if marks.get(k)}

    if prev is None:
        equity_before = start
        market_pnl = 0.0
        prev_signed = {k: 0.0 for k in SLEEVE_ORDER}
    else:
        equity_before = float(prev["equity"])
        market_pnl = 0.0
        prev_signed = {}
        for key in SLEEVE_ORDER:
            prev_mark = float((prev.get("marks") or {}).get(key) or 0)
            prev_notional = float((prev.get("notionals") or {}).get(key) or 0)
            now_mark = clean_marks.get(key) or 0
            if prev_mark > 0 and now_mark > 0:
                marked = prev_notional * (now_mark / prev_mark)
                market_pnl += marked - prev_notional
                prev_signed[key] = marked
            else:
                prev_signed[key] = prev_notional
        equity_before = float(prev["equity"]) + market_pnl

    notionals = {k: equity_before * float(weights.get(k) or 0.0) for k in SLEEVE_ORDER}
    turnover = sum(abs(notionals[k] - prev_signed.get(k, 0.0)) for k in SLEEVE_ORDER)
    fee = turnover * FEE_ONE_WAY
    equity = equity_before - fee
    # 수수료 차감 후 명목을 다시 맞춘다.
    notionals = {k: equity * float(weights.get(k) or 0.0) for k in SLEEVE_ORDER}
    base = float(prev["equity"]) if prev else start
    row = {
        "date": asof,
        "equity": equity,
        "pnl": equity - base,
        "market_pnl": market_pnl,
        "fee": fee,
        "ret": (equity / base - 1.0) if base else 0.0,
        "cum": equity / start - 1.0,
        "weights": {k: float(weights.get(k) or 0.0) for k in SLEEVE_ORDER},
        "marks": {k: clean_marks.get(k) for k in SLEEVE_ORDER},
        "notionals": notionals,
        "stance": stance,
    }
    days.append(row)
    ledger["equity"] = equity
    return row
