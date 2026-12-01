"""각 사이트의 전망을 읽고, 표본외 성적과 펀딩으로 얼마나 믿을지 정한다."""
from __future__ import annotations

import math
from datetime import datetime
from typing import Any, Dict, List, Optional

from pipeline.config import (
    CARRY_MAX,
    CARRY_MIN,
    FUNDING_CAP,
    FUNDING_FLOOR,
    FUNDING_MIN_OBS,
    LIVE_FULL_N,
    PAGES,
    PRIOR_SHARPE,
    STALE_DAYS,
    SYMBOLS,
    TILT_FULL_SCORE,
    TILT_MAX,
    TILT_MIN,
)


def num(value: Any) -> Optional[float]:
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
    p10 = num(horizon6.get("p10"))
    p90 = num(horizon6.get("p90"))
    if price <= 0 or p10 is None or p90 is None or p10 <= 0 or p90 <= p10:
        return None
    sigma_6m = (math.log(p90) - math.log(p10)) / (2 * 1.28155156554)
    if sigma_6m <= 0:
        return None
    return sigma_6m * math.sqrt(2.0)


def annual_mu(exp6: float, exp12: float) -> float:
    """6개월 수익을 복리로 연율화한 뒤 12개월 기대와 65:35로 섞는다."""
    mu6 = (1.0 + exp6) ** 2 - 1.0
    return 0.65 * mu6 + 0.35 * exp12


def skill_of(sleeve: Dict[str, Any], live: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """예측력 점수 0~0.35. live 는 pipeline.track 의 1개월 실전 채점(이 포트폴리오가 직접 기록)."""
    notes: List[str] = []
    e12 = _ensemble(sleeve, "12")
    e6 = _ensemble(sleeve, "6")
    ic = num(e12.get("ic_ens"))
    ic_src = "12개월 앙상블 IC"
    if ic is None:
        ic = num(e6.get("ic_ens"))
        ic_src = "6개월 앙상블 IC"
    w_prior = num(e12.get("w_prior"))
    if w_prior is None:
        w_prior = num(e6.get("w_prior"))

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

    pred = num(e12.get("oos_mean_pred_ann"))
    real = num(e12.get("oos_mean_real_ann"))
    if pred is None or real is None:
        pred = num(e6.get("oos_mean_pred_ann"))
        real = num(e6.get("oos_mean_real_ann"))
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
    cover = num(bt.get("cover80"))
    bias = num(bt.get("bias"))
    direction = num(bt.get("dir_hit"))
    bt_ic = num(bt.get("ic"))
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
    live = live or {}
    live_n = int(live.get("n_eff") or 0)
    n_eval = max(n_eval, live_n)
    live_cover = num(live.get("cover80"))
    live_hit = num(live.get("hit"))
    if skill > 0 and live_n >= 6 and live_cover is not None and (live_cover < 0.55 or live_cover > 0.97):
        skill *= 0.5
        notes.append(
            "실전 1개월 80%% 구간 적중이 %.0f%%(겹치지 않는 표본 %d개)라 전망의 불확실성 표시를 믿기 어렵습니다. 반영 비율을 반으로 줄입니다."
            % (live_cover * 100, live_n)
        )
    if skill > 0 and live_n >= 12 and live_hit is not None and live_hit < 0.45:
        skill = 0.0
        notes.append("실전 1개월 방향 적중이 %.0f%%(표본 %d개)로 동전보다 못해 전망 반영을 0으로 둡니다." % (live_hit * 100, live_n))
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
        "live_n": live_n,
        "live_hit": live_hit,
        "live_cover80": live_cover,
        "cover80": cover,
        "bias": bias,
        "dir_hit": direction,
        "oos_pred": pred,
        "oos_real": real,
        "w_prior": w_prior,
        "notes": notes,
    }


def funding_estimate(rates: List[float], interval_hours: float) -> Dict[str, Any]:
    """최근 펀딩 기록의 평균을 연율로 바꾼다. 기록이 짧으면 받는 펀딩은 믿지 않는다."""
    clean = [rate for rate in rates if rate is not None]
    if not clean or interval_hours <= 0:
        return {"ann": 0.0, "raw_ann": None, "n": 0, "note": "펀딩 기록이 없어 0으로 둡니다."}
    per_year = 24.0 / interval_hours * 365.0
    raw = sum(clean) / len(clean) * per_year
    used = raw
    note = "최근 %d회 펀딩 평균은 연 %+.1f%%입니다." % (len(clean), raw * 100)
    if len(clean) < FUNDING_MIN_OBS and used < 0:
        used = 0.0
        note += " 기록이 %d회보다 짧아 받는 펀딩은 수익으로 넣지 않습니다." % FUNDING_MIN_OBS
    used = max(FUNDING_FLOOR, min(FUNDING_CAP, used))
    return {"ann": used, "raw_ann": raw, "n": len(clean), "note": note}


def carry_multiplier(funding_ann: float, vol: float) -> float:
    """롱이 내는 펀딩만큼 가정 샤프를 깎은 비율. 0.0~1.2."""
    if vol <= 0:
        return 1.0
    ratio = (PRIOR_SHARPE - funding_ann / vol) / PRIOR_SHARPE
    return max(CARRY_MIN, min(CARRY_MAX, ratio))


def tilt_multiplier(mu_raw: float, skill: float) -> Dict[str, Any]:
    """위험균등 비중에 사이트 전망을 곱한다. 부호를 뒤집거나 숏을 만들지는 않는다."""
    notes: List[str] = []
    score = max(-1.0, min(1.0, mu_raw / TILT_FULL_SCORE))
    if skill <= 0:
        score *= 0.5
        cred = 0.30
        notes.append("표본외 IC가 0 이하라 전망 가감은 절반, 강도 30%만 적용합니다.")
    else:
        cred = 0.40 + 0.45 * min(1.0, skill / 0.20)
        notes.append("전망 가감 강도는 %.0f%%입니다." % (cred * 100))
    multiplier = max(TILT_MIN, min(TILT_MAX, 1.0 + 0.50 * score * cred))
    return {"multiplier": multiplier, "score": score, "cred": cred, "notes": notes}


def _vol_of(sleeve: Dict[str, Any], price: float, horizon6: Dict[str, Any]) -> float:
    basket = sleeve.get("basket") or {}
    vol_basket = num(basket.get("vol_ann"))
    vol_implied = implied_vol_ann(price, horizon6)
    candidates = [
        value
        for value in (vol_basket, vol_implied, 0.25)
        if value is not None and value > 0
    ]
    return min(0.80, max(candidates))


def prepare_sleeve(
    code: str, sleeve: Dict[str, Any], asof: str, live: Optional[Dict[str, Any]] = None
) -> Dict[str, Any]:
    meta = sleeve.get("meta") or {}
    analysis = sleeve.get("analysis") or {}
    h6 = _horizon(sleeve, 6)
    h12 = _horizon(sleeve, 12)
    price = num(meta.get("price")) or 0.0
    exp6 = num(h6.get("exp_return")) or 0.0
    exp12 = num(h12.get("exp_return")) or 0.0
    date = str(meta.get("date") or meta.get("analysis_date") or "")
    stale = False
    age_days = None
    if date:
        try:
            age = datetime.strptime(asof, "%Y-%m-%d") - datetime.strptime(
                date[:10], "%Y-%m-%d"
            )
            age_days = age.days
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
        "industry_score": num(analysis.get("industry_score")),
        "asof": date[:10],
        "stale": stale,
        "age_days": age_days,
        "etf_price": price,
        "exp6": exp6,
        "exp12": exp12,
        "prob_up_6": num(h6.get("prob_up")),
        "prob_loss30_6": num(h6.get("prob_loss_30")),
        "prob_dd50_6": num(h6.get("prob_dd_50")),
        "mu_raw": annual_mu(exp6, exp12),
        "forward_vol": _vol_of(sleeve, price, h6),
        "skill_detail": skill_of(sleeve, live),
    }
