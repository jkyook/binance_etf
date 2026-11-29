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


SAMPLE_START = "2016-01"
MIN_MONTHS = 36


def port_vol(
    weights: Dict[str, float],
    vols: Dict[str, float],
    corr: Optional[Dict[str, Dict[str, float]]] = None,
) -> float:
    matrix = corr or CORR
    variance = 0.0
    for left in SLEEVE_ORDER:
        for right in SLEEVE_ORDER:
            pair = matrix.get(left) or {}
            variance += (
                weights.get(left, 0.0)
                * weights.get(right, 0.0)
                * vols.get(left, 0.0)
                * vols.get(right, 0.0)
                * float(pair.get(right, CORR[left][right]))
            )
    if variance <= 0:
        variance = sum(
            (weights.get(k, 0.0) * vols.get(k, 0.0)) ** 2 for k in SLEEVE_ORDER
        )
    return math.sqrt(max(variance, 0.0))


def scale_weights(
    weights: Dict[str, float],
    vols: Dict[str, float],
    corr: Optional[Dict[str, Dict[str, float]]] = None,
) -> Dict[str, float]:
    scaled = {}
    for key in SLEEVE_ORDER:
        value = weights.get(key, 0.0)
        scaled[key] = max(-MAX_WEIGHT, min(MAX_WEIGHT, value))
    gross = sum(abs(value) for value in scaled.values())
    if gross > GROSS_CAP and gross > 0:
        factor = GROSS_CAP / gross
        scaled = {key: value * factor for key, value in scaled.items()}
    vol = port_vol(scaled, vols, corr)
    if vol > TARGET_VOL and vol > 0:
        factor = TARGET_VOL / vol
        scaled = {key: value * factor for key, value in scaled.items()}
    return {key: (0.0 if abs(value) < DUST else value) for key, value in scaled.items()}


def _month_levels(sleeve: Dict[str, Any]) -> Dict[str, float]:
    levels: Dict[str, float] = {}
    for row in sleeve.get("history_basket") or []:
        if not isinstance(row, dict):
            continue
        month = str(row.get("d") or "")[:7]
        value = _f(row.get("v"))
        if len(month) == 7 and value is not None and value > 0:
            levels[month] = value
    return levels


def estimate_sample(sleeves: Dict[str, Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    """2016년 이후 월간 바스켓 수익으로 변동성·상관·기간 수익을 추정한다."""
    levels = {code: _month_levels(sleeves.get(code) or {}) for code in SLEEVE_ORDER}
    if any(len(levels[code]) < MIN_MONTHS for code in SLEEVE_ORDER):
        return None
    common = None
    for code in SLEEVE_ORDER:
        months = {month for month in levels[code] if month >= SAMPLE_START}
        common = months if common is None else common & months
    months = sorted(common or [])
    if len(months) < MIN_MONTHS + 1:
        return None
    rets = {code: [] for code in SLEEVE_ORDER}
    simple = {code: [] for code in SLEEVE_ORDER}
    ends = []
    for prev, curr in zip(months, months[1:]):
        ends.append(curr)
        for code in SLEEVE_ORDER:
            ratio = levels[code][curr] / levels[code][prev]
            rets[code].append(math.log(ratio))
            simple[code].append(ratio - 1.0)
    count = len(rets["DRAM"])
    if count < MIN_MONTHS:
        return None
    ann: Dict[str, float] = {}
    sample_vol: Dict[str, float] = {}
    corr: Dict[str, Dict[str, float]] = {code: {} for code in SLEEVE_ORDER}
    means = {}
    sds = {}
    for code in SLEEVE_ORDER:
        series = rets[code]
        mean = sum(series) / count
        var = sum((value - mean) ** 2 for value in series) / (count - 1)
        sd = math.sqrt(max(var, 0.0))
        means[code] = mean
        sds[code] = sd
        ann[code] = math.exp(mean * 12) - 1.0
        sample_vol[code] = sd * math.sqrt(12.0)
    for left in SLEEVE_ORDER:
        for right in SLEEVE_ORDER:
            if sds[left] <= 0 or sds[right] <= 0:
                corr[left][right] = 1.0 if left == right else 0.0
                continue
            cov = sum(
                (rets[left][i] - means[left]) * (rets[right][i] - means[right])
                for i in range(count)
            ) / (count - 1)
            corr[left][right] = cov / (sds[left] * sds[right])
    return {
        "start": months[0],
        "end": months[-1],
        "n_months": count,
        "ann_return": ann,
        "sample_vol": sample_vol,
        "corr": corr,
        "simple": simple,
        "ends": ends,
    }


def equal_risk_weights(
    vols: Dict[str, float], corr: Dict[str, Dict[str, float]]
) -> Dict[str, float]:
    """롱온리 위험균등. 상관과 변동성만 쓰고 기대수익은 넣지 않는다."""
    codes = [code for code in SLEEVE_ORDER if vols.get(code, 0.0) > 0]
    out = {code: 0.0 for code in SLEEVE_ORDER}
    count = len(codes)
    if count == 0:
        return out
    inverse = [1.0 / vols[code] for code in codes]
    total = sum(inverse)
    weights = {code: value / total for code, value in zip(codes, inverse)}
    for _ in range(60):
        marginal = {}
        for left in codes:
            marginal[left] = sum(
                weights[right] * vols[left] * vols[right] * corr[left][right]
                for right in codes
            )
        variance = sum(weights[code] * marginal[code] for code in codes)
        if variance <= 1e-12:
            break
        target = variance / count
        for code in codes:
            contribution = weights[code] * marginal[code]
            if contribution <= 1e-12:
                weights[code] *= 1.5
            else:
                weights[code] *= target / contribution
            if weights[code] < 0:
                weights[code] = 0.0
        total = sum(weights.values())
        if total <= 0:
            break
        for code in codes:
            weights[code] /= total
    out.update(weights)
    return out


def tilt_multiplier(
    mu_raw: float,
    skill: float,
    ann_return: Optional[float],
    avg_corr: Optional[float],
) -> Dict[str, Any]:
    """위험균등 비중에 분석 전망을 곱한다. 부호를 뒤집거나 숏을 만들지는 않는다."""
    notes: List[str] = []
    score = max(-1.0, min(1.0, mu_raw / 0.08))
    if skill <= 0:
        score *= 0.5
        cred = 0.30
        notes.append("표본외 IC가 0 이하라 분석 가감은 원시 전망의 절반, 강도 30%만 적용합니다.")
    else:
        cred = 0.40 + 0.45 * min(1.0, skill / 0.20)
        notes.append("분석 가감 강도는 %.0f%%입니다." % (cred * 100))
    multiplier = max(0.40, min(1.60, 1.0 + 0.50 * score * cred))
    hedge_cut = False
    if (
        ann_return is not None
        and ann_return < 0
        and mu_raw < 0
        and avg_corr is not None
        and avg_corr > -0.05
    ):
        multiplier *= 0.55
        hedge_cut = True
        notes.append(
            "2016년 이후 수익이 %+.0f%%이고 나머지와의 평균 상관이 %+.2f입니다. "
            "헤지가 아니므로 위험균등 비중을 더 줄입니다." % (ann_return * 100, avg_corr)
        )
    return {
        "multiplier": multiplier,
        "score": score,
        "cred": cred,
        "hedge_cut": hedge_cut,
        "notes": notes,
    }


def risk_grade(vol: float) -> Dict[str, str]:
    """국내 집합투자기구 투자위험등급의 변동성 구간과 같은 경계."""
    bands = (
        (0.25, "1등급", "매우 높은 위험"),
        (0.15, "2등급", "높은 위험"),
        (0.10, "3등급", "다소 높은 위험"),
        (0.05, "4등급", "보통 위험"),
        (0.005, "5등급", "낮은 위험"),
    )
    for threshold, grade, name in bands:
        if vol >= threshold:
            return {"grade": grade, "name": name}
    return {"grade": "6등급", "name": "매우 낮은 위험"}


def _compound(values):
    wealth = 1.0
    for value in values:
        wealth *= 1.0 + value
    return wealth


def path_stats(simple, ends):
    count = len(simple)
    if count < 2 or len(ends) != count:
        return None
    wealth = 1.0
    peak = 1.0
    peak_at = ends[0]
    maxdd = 0.0
    dd_from = ends[0]
    dd_to = ends[0]
    for ret, month in zip(simple, ends):
        wealth *= 1.0 + ret
        if wealth >= peak:
            peak = wealth
            peak_at = month
        drawdown = wealth / peak - 1.0
        if drawdown < maxdd:
            maxdd = drawdown
            dd_from = peak_at
            dd_to = month
    mean = sum(simple) / count
    var = sum((value - mean) ** 2 for value in simple) / (count - 1)
    vol = math.sqrt(max(var, 0.0)) * math.sqrt(12.0)
    cagr = wealth ** (12.0 / count) - 1.0
    downside = sum(min(0.0, value) ** 2 for value in simple) / count
    down_vol = math.sqrt(downside) * math.sqrt(12.0)
    best_i = max(range(count), key=lambda i: simple[i])
    worst_i = min(range(count), key=lambda i: simple[i])
    return {
        "n_months": count,
        "cagr": cagr,
        "vol": vol,
        "sharpe": (cagr / vol) if vol > 1e-12 else None,
        "sortino": (cagr / down_vol) if down_vol > 1e-12 else None,
        "calmar": (cagr / abs(maxdd)) if maxdd < 0 else None,
        "maxdd": maxdd,
        "maxdd_from": dd_from,
        "maxdd_to": dd_to,
        "best": simple[best_i],
        "best_month": ends[best_i],
        "worst": simple[worst_i],
        "worst_month": ends[worst_i],
        "win_rate": sum(1 for value in simple if value > 0) / float(count),
    }


def _blend(simple_by_code, weights):
    count = len(next(iter(simple_by_code.values())))
    out = []
    for index in range(count):
        out.append(
            sum(
                weights.get(code, 0.0) * simple_by_code[code][index]
                for code in SLEEVE_ORDER
            )
        )
    return out


def _beta(port, bench):
    count = len(port)
    if count < 3:
        return None
    mean_p = sum(port) / count
    mean_b = sum(bench) / count
    var_b = sum((value - mean_b) ** 2 for value in bench) / (count - 1)
    if var_b <= 1e-18:
        return None
    cov = sum(
        (left - mean_p) * (right - mean_b) for left, right in zip(port, bench)
    ) / (count - 1)
    return cov / var_b


def _window_row(values, size):
    if len(values) < size:
        return {"cum": None, "ann": None}
    chunk = values[-size:]
    wealth = _compound(chunk)
    return {"cum": wealth - 1.0, "ann": wealth ** (12.0 / size) - 1.0}


def build_factsheet(sample, mix, order, mu_raw, mu_shrunk, ex_ante_mix, ex_ante_order):
    def expected(weights, forecasts):
        return sum(
            weights.get(code, 0.0) * forecasts.get(code, 0.0) for code in SLEEVE_ORDER
        )

    books = {}
    series = {}
    ends = (sample or {}).get("ends") or []
    simple = (sample or {}).get("simple")
    equity = ("DRAM", "ARTY", "XBI")
    bench = None
    if simple and ends:
        bench_w = {
            code: (1.0 / 3.0 if code in equity else 0.0) for code in SLEEVE_ORDER
        }
        bench = _blend(simple, bench_w)
        for key, weights, vol in (
            ("mix", mix, ex_ante_mix),
            ("order", order, ex_ante_order),
        ):
            blended = _blend(simple, weights)
            stats = path_stats(blended, ends)
            if stats is not None:
                stats["beta"] = _beta(blended, bench)
            grade = risk_grade(vol)
            series[key] = blended
            books[key] = {
                "expected_raw": expected(weights, mu_raw),
                "expected_shrunk": expected(weights, mu_shrunk),
                "ex_ante_vol": vol,
                "grade": grade["grade"],
                "grade_name": grade["name"],
                "hist": stats,
            }
    else:
        for key, weights, vol in (
            ("mix", mix, ex_ante_mix),
            ("order", order, ex_ante_order),
        ):
            grade = risk_grade(vol)
            books[key] = {
                "expected_raw": expected(weights, mu_raw),
                "expected_shrunk": expected(weights, mu_shrunk),
                "ex_ante_vol": vol,
                "grade": grade["grade"],
                "grade_name": grade["name"],
                "hist": None,
            }
    periods = []
    if ends:
        year = ends[-1][:4]
        ytd = {"label": "연초 이후"}
        for key in ("mix", "order"):
            chosen = [
                value
                for value, month in zip(series.get(key) or [], ends)
                if month.startswith(year)
            ]
            ytd[key] = (_compound(chosen) - 1.0) if chosen else None
            ytd[key + "_ann"] = None
        periods.append(ytd)
    for label, size in (
        ("1개월", 1),
        ("3개월", 3),
        ("6개월", 6),
        ("1년", 12),
        ("3년", 36),
        ("5년", 60),
        ("10년", 120),
    ):
        row = {"label": label}
        for key in ("mix", "order"):
            window = _window_row(series.get(key) or [], size)
            row[key] = window["cum"]
            row[key + "_ann"] = window["ann"] if size >= 12 else None
        periods.append(row)
    full = {"label": "전체(연)"}
    for key in ("mix", "order"):
        hist = (books.get(key) or {}).get("hist") or {}
        full[key] = None
        full[key + "_ann"] = hist.get("cagr")
    periods.append(full)
    path = None
    if series.get("mix") and ends:
        start = (sample or {}).get("start")

        def wealth(values):
            level = 1.0
            out = [1.0]
            for value in values:
                level *= 1.0 + value
                out.append(round(level, 4))
            return out

        months = ([start] if start else []) + list(ends)
        mix_path = wealth(series["mix"])
        order_path = wealth(series.get("order") or [])
        if len(months) == len(mix_path) == len(order_path):
            path = {"months": months, "mix": mix_path, "order": order_path}
    return {
        "rf": 0.0,
        "benchmark": "DRAM·ARTY·XBI 동일가중",
        "books": books,
        "periods": periods,
        "path": path,
        "sample_start": (sample or {}).get("start"),
        "sample_end": (sample or {}).get("end"),
        "n_months": (sample or {}).get("n_months") or 0,
    }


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
    sample = estimate_sample(sleeves)
    corr = sample["corr"] if sample else CORR
    vols = {}
    for row in prepared:
        code = row["code"]
        forward = row["vol"]
        realized = (sample or {}).get("sample_vol", {}).get(code) if sample else None
        vols[code] = max(forward, realized or 0.0)
    base = equal_risk_weights(vols, corr)

    traded_raw: Dict[str, float] = {}
    naive_raw: Dict[str, float] = {}
    cards: List[Dict[str, Any]] = []
    for row in prepared:
        code = row["code"]
        mark = marks.get(code) or {}
        funding = _f(mark.get("funding_ann")) or 0.0
        hurdle = HURDLE_ANN + max(0.0, funding)
        mu = row["mu_raw"] * row["skill_detail"]["skill"]
        dd = row.get("prob_dd50_6")
        if mu > 0 and dd is not None and dd >= 0.08:
            mu *= 0.5
            row["skill_detail"]["notes"].append(
                "6개월 안에 고점 대비 -50%% 경로 확률이 %.0f%%라 롱 기대를 반으로 줄입니다." % (dd * 100)
            )
        others = [other for other in SLEEVE_ORDER if other != code]
        avg_corr = sum(corr[code][other] for other in others) / len(others)
        ann_return = (sample or {}).get("ann_return", {}).get(code) if sample else None
        if row["stale"]:
            tilt = {
                "multiplier": 0.0,
                "score": 0.0,
                "cred": 0.0,
                "hedge_cut": False,
                "notes": ["분석일이 3일을 넘겨 이 슬리브 비중을 0으로 둡니다."],
            }
        else:
            tilt = tilt_multiplier(
                row["mu_raw"], row["skill_detail"]["skill"], ann_return, avg_corr
            )
        traded_raw[code] = 0.0 if row["stale"] else base[code] * tilt["multiplier"]
        naive_mu = 0.0 if row["stale"] else row["mu_raw"]
        naive_raw[code] = _raw_weight(naive_mu, vols[code], True)
        row["tilt"] = tilt
        row["avg_corr"] = avg_corr
        row["ann_return"] = ann_return
        row["base_weight"] = base[code]
        row["mu_used"] = mu
        row["hurdle"] = hurdle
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
                "notes": row["skill_detail"]["notes"] + row["tilt"]["notes"],
                "blocked": row["tilt"]["notes"][-1] if row["stale"] else None,
                "industry_score": row["industry_score"],
                "base_weight": row["base_weight"],
                "multiplier": row["tilt"]["multiplier"],
                "ann_return": row["ann_return"],
                "avg_corr": row["avg_corr"],
                "sample_vol": vols[code],
            }
        )

    mix_total = sum(max(0.0, traded_raw[code]) for code in SLEEVE_ORDER)
    mix = {
        code: (traded_raw[code] / mix_total if mix_total > 0 else 0.0)
        for code in SLEEVE_ORDER
    }
    weights = scale_weights(mix, vols, corr)
    naive = scale_weights(naive_raw, vols, corr)
    for card in cards:
        card["mix_weight"] = mix[card["code"]]
        card["weight"] = weights[card["code"]]
        card["naive_weight"] = naive[card["code"]]
        card["text"] = _blurb(card)

    gross = sum(abs(weights[k]) for k in SLEEVE_ORDER)
    net = sum(weights[k] for k in SLEEVE_ORDER)
    pvol = port_vol(weights, vols, corr)
    mix_vol = port_vol(mix, vols, corr)
    mu_raw_map = {card["code"]: card["mu_raw"] for card in cards}
    mu_map = {card["code"]: card["mu"] for card in cards}
    mu_port = sum(weights[code] * mu_map[code] for code in SLEEVE_ORDER)
    factsheet = build_factsheet(sample, mix, weights, mu_raw_map, mu_map, mix_vol, pvol)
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
            "mix_vol": mix_vol,
            "mix_mu": factsheet["books"]["mix"]["expected_raw"],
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
        "factsheet": factsheet,
        "risk": {
            "method": "롱온리 위험균등 후 분석 가감",
            "sample_start": sample["start"] if sample else None,
            "sample_end": sample["end"] if sample else None,
            "n_months": sample["n_months"] if sample else 0,
            "codes": list(SLEEVE_ORDER),
            "corr": [
                [corr[left][right] for right in SLEEVE_ORDER] for left in SLEEVE_ORDER
            ],
            "base_weights": base,
            "mix_weights": mix,
        },
    }


RULES = [
    "거래 대상은 바이낸스 USD-M 트래디파이 무기한 DRAMUSDT, ARTYUSDT, XBIUSDT, TMFUSDT 뿐입니다.",
    "기본 비중은 2016년 이후 월간 바스켓 수익의 변동성과 상관으로 맞춘 롱온리 위험균등입니다. 기대수익은 이 단계에 넣지 않습니다.",
    "위험균등 비중을 합이 1이 되도록 다시 나눈 값이 네 상품의 구성입니다.",
    "각 사이트 전망은 그 구성을 0.4배에서 1.6배 사이에서만 가감합니다. 연 8% 기대를 가감 만점으로 봅니다.",
    "표본외 IC가 0 이하면 그 가감을 절반으로 줄입니다. IC가 있어도 반영 강도는 0.85를 넘기지 않습니다.",
    "2016년 이후 수익이 음수이고 다른 슬리브와 평균 상관이 -0.05보다 높으면 헤지로 보지 않고 비중을 한 번 더 줄입니다.",
    "가감 뒤 구성을 예상 변동성 연 10%, 종목 25%, 총노출 60% 안에 맞게 줄입니다. 줄어든 만큼이 현금입니다.",
    "숏은 열지 않습니다.",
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
    if card.get("ann_return") is not None:
        parts.append(
            "2016년 이후 바스켓 수익은 연 %+.0f%%, 나머지와 평균 상관은 %+.2f입니다."
            % (card["ann_return"] * 100, card.get("avg_corr") or 0)
        )
    parts.append(
        "위험균등 구성 %.0f%%에 분석 배수 %.2f를 곱해 구성 %.0f%%가 됐고, 변동성 한도 뒤 주문 비중은 %.0f%%입니다."
        % (
            card.get("base_weight", 0) * 100,
            card.get("multiplier", 0),
            card.get("mix_weight", 0) * 100,
            card.get("weight", 0) * 100,
        )
    )
    parts.extend(card["notes"])
    if card["blocked"]:
        parts.append(card["blocked"])
    if card["basis"] is not None and abs(card["basis"]) >= 0.01:
        parts.append("바이낸스 마크가 ETF 가격 대비 %+.2f%%입니다." % (card["basis"] * 100))
    return " ".join(parts)


def _stance(gross: float, cards: List[Dict[str, Any]]) -> tuple:
    if gross < 0.02:
        missing = [c["code"] for c in cards if c["stale"]]
        detail = "분석이 비어 비중을 두지 않습니다."
        if missing:
            detail = "%s 분석이 3일을 넘겼거나 비어 있습니다." % ", ".join(missing)
        return ("관망", "현금을 유지합니다", detail)
    return (
        "운용",
        "위험균등에 분석을 가감한 구성입니다",
        "2016년 이후 수익·변동성·상관으로 네 상품의 위험균등 비중을 만들고, "
        "각 사이트 전망으로 그 비중만 늘리거나 줄였습니다. "
        "포트폴리오 예상 변동성이 연 10%를 넘으면 같은 비율로 줄이고 나머지는 현금입니다.",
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
