"""dream-etf 장부 조립.

1. 위험균등: 과거 36개월 월간 바스켓 수익으로 변동성·상관을 재고 롱온리 위험균등.
   TMF 는 같은 36개월 주식 슬리브와의 상관이 낮을수록 위험 예산을 크게 준다(-0.2 이하 100%, +0.1 이상 0).
   금리 추세 조건(2026-12-06~): 10년물이 12개월 +0.25%p 이상 올랐으면 TMF 예산 0(rates).
2. 가감: 사이트 전망 배수(0.4~1.6) × 펀딩 배수(0~1.2). 합쳐서 0~1.6.
3. 구성: 가감 뒤 합 100%로 다시 나눈 여덟 상품의 섞는 비율.
4. 주문: 종목 상한 25%(초과분은 현금). 총노출·변동성 축약은 해제. 기준금액×비중 < 최소 주문이면 목표 0.
5. 추세 이탈(2026-12-06~): 직전 10개월 수익 < 0 인 슬리브는 하한 2.5%만 남기고 현금(재분배 없음, trend).
6. 조건부 시장 헤지(2026-12-05~): SPY 10개월 수익 < 0 이면 남은 주식 5종 비중 합만큼 SPYUSDT 숏(market_hedge).

규칙 자체(1·4단계)는 backtest.walk_forward 로 1999년부터 매달 검증한다.
세부 계산은 signals / risk / backtest / factsheet / ledger 모듈에 있고,
이 파일은 기존 import 경로를 유지한다.
"""
from __future__ import annotations

from datetime import datetime
from typing import Any, Dict, List, Optional, Tuple

from pipeline import market_hedge
from pipeline.backtest import walk_forward
from pipeline.config import (
    CORR,
    GROSS_CAP,
    HEDGE_CORR_FULL,
    HEDGE_CORR_ZERO,
    HEDGE_SLEEVE,
    KELLY,
    KST,
    LOOKBACK_MONTHS,
    MARKET_HEDGE,
    TREND_EXIT_FLOOR,
    MAX_WEIGHT,
    PAGES,
    PRIOR_HAIRCUT,
    PRIOR_MAX,
    PRIOR_MIN,
    PRIOR_MIN_MONTHS,
    PRIOR_SHARPE,
    REBALANCE_BAND,
    SIZING_USDT,
    SLEEVE_ORDER,
    SOURCES,
    SYMBOLS,
    TARGET_VOL,
    FEE_ONE_WAY,
    REVIEW_FULL_N,
    REVIEW_WEIGHT,
    SLEEVE_LEGS,
    TILT_MAX,
    TRACK_H,
)
from pipeline.factsheet import _beta, _wealth, build_factsheet, path_stats, risk_grade
from pipeline.proxy import PROXY, PROXY_NAME, align, proxy_sleeves
from pipeline.ledger import apply_mark, new_ledger
from pipeline.risk import (
    base_allocation,
    drop_untradeable,
    equal_risk_weights,
    long_run_return,
    monthly_returns,
    port_vol,
    risk_contributions,
    scale_weights,
    window_stats,
)
from pipeline.trend import sleeve_trail
from pipeline import rates as rate_mod
from pipeline.signals import (
    annual_mu,
    carry_multiplier,
    implied_vol_ann,
    num,
    prepare_sleeve,
    skill_of,
    tilt_multiplier,
)

__all__ = [
    "KST",
    "PAGES",
    "SLEEVE_ORDER",
    "SOURCES",
    "SYMBOLS",
    "annual_mu",
    "apply_mark",
    "build_book",
    "build_factsheet",
    "equal_risk_weights",
    "implied_vol_ann",
    "new_ledger",
    "path_stats",
    "port_vol",
    "risk_grade",
    "scale_weights",
    "skill_of",
    "tilt_multiplier",
    "today_kst",
]


def today_kst(now: Optional[datetime] = None) -> str:
    return (now or datetime.now(KST)).strftime("%Y-%m-%d")


def _naive_weight(mu: float, vol: float) -> float:
    """기각된 점예측 추종(분수 켈리). 숏까지 허용한 비교용."""
    if vol <= 0 or mu == 0:
        return 0.0
    weight = (mu / (vol * vol)) * KELLY
    cap = MAX_WEIGHT if weight > 0 else 0.15
    return max(-cap, min(MAX_WEIGHT, weight))


def _risk_inputs(
    sleeves: Dict[str, Dict[str, Any]]
) -> Tuple[Optional[Dict[str, Any]], Optional[Dict[str, Any]]]:
    returns = monthly_returns(sleeves)
    if returns is None:
        return None, None
    return returns, window_stats(
        returns["simple"], len(returns["ends"]), avail=returns.get("avail")
    )


def _prior(sleeve: Dict[str, Any]) -> Dict[str, Any]:
    """기대수익 사전값: 바스켓 장기 연복리 × PRIOR_HAIRCUT, PRIOR_MIN~MAX. 이력이 짧으면 0."""
    info = long_run_return(sleeve)
    if not info or info["months"] < PRIOR_MIN_MONTHS:
        return {
            "prior": 0.0,
            "note": "바스켓 이력이 %d개월 미만이라 장기 평균 기대를 0으로 둡니다." % PRIOR_MIN_MONTHS,
        }
    prior = max(PRIOR_MIN, min(PRIOR_MAX, info["cagr"] * PRIOR_HAIRCUT))
    return {
        "prior": prior,
        "cagr": info["cagr"],
        "months": info["months"],
        "note": (
            "장기 평균 기대 연 %.1f%%: 바스켓 %s~%s 연복리 %.1f%%의 %.0f%%(생존 편향 감안, %.0f~%.0f%%로 제한). "
            "전망은 예측력만큼만 이 값에서 벗어납니다."
            % (
                prior * 100,
                info["start"],
                info["end"],
                info["cagr"] * 100,
                PRIOR_HAIRCUT * 100,
                PRIOR_MIN * 100,
                PRIOR_MAX * 100,
            )
        ),
    }


def build_book(
    sleeves: Dict[str, Dict[str, Any]],
    marks: Dict[str, Dict[str, Any]],
    asof: str,
    generated_at: str,
    proxy: Optional[Dict[str, Any]] = None,
    track: Optional[Dict[str, Any]] = None,
    review: Optional[Dict[str, Any]] = None,
    market: Optional[Dict[str, Any]] = None,
    rates: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    by_code = (track or {}).get("by_code") or {}
    prepared = [
        prepare_sleeve(
            code, sleeves[code], asof, (by_code.get(code) or {}).get(str(TRACK_H))
        )
        for code in SLEEVE_ORDER
    ]
    review_weight, review_note = _review_weight(track, review)
    review_rows = (review or {}).get("sleeves") or {}
    returns, stats = _risk_inputs(sleeves)
    corr = stats["corr"] if stats else CORR
    trailing = stats["vol"] if stats else {}
    vols = {
        row["code"]: max(row["forward_vol"], trailing.get(row["code"], 0.0))
        for row in prepared
    }
    hedge_corr = stats["hedge_corr"] if stats else None
    rate_info = rate_mod.rate_gate(rates, asof)
    base_info = base_allocation(vols, corr, hedge_corr, rate_info["block"])
    base = base_info["weights"]

    traded_raw: Dict[str, float] = {}
    naive_raw: Dict[str, float] = {}
    funding: Dict[str, float] = {}
    cards: List[Dict[str, Any]] = []
    for row in prepared:
        code = row["code"]
        mark = marks.get(code) or {}
        fund = num(mark.get("funding_ann")) or 0.0
        funding[code] = fund
        skill = row["skill_detail"]["skill"]
        notes = list(row["skill_detail"]["notes"])
        prior_info = _prior(sleeves[code])
        prior = prior_info["prior"]
        mu = prior + skill * (row["mu_raw"] - prior)
        notes.append(prior_info["note"])
        dd = row.get("prob_dd50_6")
        if mu > 0 and dd is not None and dd >= 0.08:
            mu *= 0.5
            notes.append(
                "6개월 안에 고점 대비 -50%% 경로 확률이 %.0f%%라 롱 기대를 반으로 줄입니다." % (dd * 100)
            )

        tilt = tilt_multiplier(row["mu_raw"], skill)
        carry = carry_multiplier(fund, vols[code])
        notes.extend(tilt["notes"])
        if code in SLEEVE_LEGS:
            notes.append(
                "바이낸스에 %s 선물이 없어 %s로 나눠 대신 담습니다. 전망과 위험은 %s 분석을 쓰므로 실제 손익은 다를 수 있습니다."
                % (
                    code,
                    "·".join("%s %.0f%%" % (leg, share * 100) for leg, share in SLEEVE_LEGS[code]),
                    code,
                )
            )
        if abs(fund) >= 0.005:
            notes.append(
                "롱 펀딩 연 %+.1f%%는 변동성 %.0f%% 대비 샤프 %+.2f에 해당해 펀딩 배수 %.2f를 곱합니다."
                % (fund * 100, vols[code] * 100, fund / vols[code], carry)
            )
        blocked = None
        if row["stale"]:
            multiplier = 0.0
            blocked = "분석일이 3일을 넘겨 이 슬리브 비중을 0으로 둡니다."
        elif code == HEDGE_SLEEVE and not base_info["hedge_on"]:
            multiplier = 0.0
            if base_info.get("rate_block"):
                blocked = (
                    "미국 10년물 금리가 %d개월 동안 %+.2f%%p(%s 말 %.2f%%) 올라 기준 %+.2f%%p 이상이라 금리 상승기로 보고 TMF를 담지 않습니다."
                    % (
                        rate_info["lookback"],
                        rate_info["change"],
                        rate_info["month"],
                        rate_info["level"] or 0,
                        rate_info["threshold"],
                    )
                )
            elif hedge_corr is None:
                blocked = "주식 슬리브와의 상관을 잴 표본이 없어 헤지로 넣지 않습니다."
            else:
                blocked = (
                    "최근 %d개월 주식 5종과 상관이 %+.2f로 %+.2f 이상이라 헤지 역할을 못 합니다. 비중을 0으로 둡니다."
                    % (stats["n"], hedge_corr, HEDGE_CORR_ZERO)
                )
        rv = review_rows.get(code) or {}
        review_mult = num(rv.get("multiplier"))
        review_eff = 1.0 + review_weight * (
            (review_mult if review_mult is not None else 1.0) - 1.0
        )
        if row["stale"] or (code == HEDGE_SLEEVE and not base_info["hedge_on"]):
            pass
        else:
            multiplier = max(
                0.0, min(TILT_MAX, tilt["multiplier"] * carry * review_eff)
            )
            if review_mult is not None and abs(review_eff - 1.0) >= 0.005:
                notes.append(
                    "종합 판단(%s) 배수 %.2f를 %.0f%%만 반영해 %.2f를 곱합니다: %s"
                    % (
                        rv.get("stance") or "—",
                        review_mult,
                        review_weight * 100,
                        review_eff,
                        rv.get("why") or "",
                    )
                )
            scale = base_info.get("hedge_scale", 1.0)
            if code == HEDGE_SLEEVE and scale < 1.0:
                notes.append(
                    "주식 5종과 상관 %+.2f라 TMF 위험 예산을 %.0f%%만 줍니다(%+.2f 이하 100%%, %+.2f 이상 0)."
                    % (hedge_corr, scale * 100, HEDGE_CORR_FULL, HEDGE_CORR_ZERO)
                )
        traded_raw[code] = base[code] * multiplier
        naive_raw[code] = (
            0.0 if row["stale"] else _naive_weight(row["mu_raw"], vols[code])
        )
        others = [other for other in SLEEVE_ORDER if other != code]
        mark_price = num(mark.get("mark"))
        basis = (
            (mark_price / row["etf_price"] - 1.0)
            # 대용 묶음은 XLP 값과 1:1 이 아니라 괴리를 재지 않는다(주문은 종목별 지수가격으로 검사).
            if mark_price and row["etf_price"] and code not in SLEEVE_LEGS
            else None
        )
        sd = row["skill_detail"]
        cards.append(
            {
                "code": code,
                "name": row["name"],
                "page": row["page"],
                "symbol": row["symbol"],
                "legs": [
                    {"code": leg, "share": share}
                    for leg, share in SLEEVE_LEGS.get(code, [])
                ],
                "headline": row["headline"],
                "regime": row["regime"],
                "summary": row["summary"],
                "industry_score": row["industry_score"],
                "asof": row["asof"],
                "stale": row["stale"],
                "age_days": row.get("age_days"),
                "etf_price": row["etf_price"],
                "mark": mark_price,
                "basis": basis,
                "funding_ann": fund,
                "funding_raw": num(mark.get("funding_raw")),
                "funding_n": mark.get("funding_n"),
                "funding_note": mark.get("funding_note") or "",
                "exp6": row["exp6"],
                "exp12": row["exp12"],
                "prob_up_6": row["prob_up_6"],
                "prob_loss30_6": row["prob_loss30_6"],
                "prob_dd50_6": row["prob_dd50_6"],
                "mu_raw": row["mu_raw"],
                "mu": mu,
                "prior": prior,
                "prior_cagr": prior_info.get("cagr"),
                "prior_months": prior_info.get("months"),
                "net_raw": row["mu_raw"] - fund,
                "vol": vols[code],
                "forward_vol": row["forward_vol"],
                "sample_vol": trailing.get(code),
                "ann_return": (stats or {}).get("ann_return", {}).get(code),
                "avg_corr": sum(corr[code][other] for other in others) / len(others),
                "skill": skill,
                "ic": sd["ic"],
                "n_evaluated": sd["n_evaluated"],
                "cover80": sd["cover80"],
                "bias": sd["bias"],
                "notes": notes,
                "blocked": blocked,
                "base_weight": base[code],
                "tilt": tilt["multiplier"],
                "carry": carry,
                "multiplier": multiplier,
                "review_mult": review_mult,
                "review_eff": review_eff,
                "review": {
                    k: rv.get(k)
                    for k in (
                        "stance",
                        "site_view",
                        "our_view",
                        "record",
                        "issues",
                        "evidence",
                        "confidence",
                        "why",
                    )
                }
                if rv
                else None,
                "track_live": by_code.get(code),
                "live_n": sd.get("live_n"),
                "live_hit": sd.get("live_hit"),
                "live_cover80": sd.get("live_cover80"),
                "bt": (sleeves[code].get("backtest") or {}).get("by_horizon"),
            }
        )

    mix_total = sum(max(0.0, value) for value in traded_raw.values())
    mix = {
        code: (traded_raw[code] / mix_total if mix_total > 0 else 0.0)
        for code in SLEEVE_ORDER
    }
    weights = scale_weights(mix, vols, corr)
    trends = {
        code: sleeve_trail(sleeves[code], asof, code=code) for code in SLEEVE_ORDER
    }
    for card in cards:
        info = trends[card["code"]]
        card["trend"] = info
        if info["exit"] and weights[card["code"]] > 0:
            weights[card["code"]] = min(weights[card["code"]], TREND_EXIT_FLOOR)
            kept = (
                "비중을 하한 %.1f%%만 남기고 나머지는 현금으로 둡니다" % (weights[card["code"]] * 100)
                if weights[card["code"]] > 0
                else "비중을 0(현금)으로 둡니다"
            )
            card[
                "blocked"
            ] = "직전 %d개월 수익이 %+.1f%%(%s 말 기준)로 하락 추세라 %s. 플러스로 돌아서면 다시 담습니다." % (
                info["lookback"],
                info["trail"] * 100,
                info["month"],
                kept,
            )
        elif info.get("reentry"):
            card["trend_note"] = (
                "직전 %d개월 수익이 %+.1f%%로 깊게 빠졌지만 최근 %d개월이 %+.1f%%로 반등해 추세 이탈을 풀고 다시 담습니다(조기 재진입)."
                % (
                    info["lookback"],
                    info["trail"] * 100,
                    info["fast_lookback"],
                    info["fast"] * 100,
                )
            )
    hedge_info = market_hedge.decide(market, weights, asof)
    weights[MARKET_HEDGE] = hedge_info["weight"]
    # 체결 불가(기준금액×비중 < 최소 주문) 목표는 0. 추세 하한 2.5%×1000=25 < BTC 50 같은 경우를 막는다.
    tradeable = drop_untradeable(weights, SIZING_USDT)
    weights = tradeable["weights"]
    for code, info in (tradeable.get("dropped") or {}).items():
        if code == MARKET_HEDGE:
            hedge_info["weight"] = 0.0
            hedge_info["note"] = (
                (hedge_info.get("note") or "")
                + " 다만 목표 명목 %.0f USDT가 최소 주문 %.0f USDT보다 작아 헤지를 끕니다."
                % (info["notional"], info["min_notional"])
            ).strip()
            continue
        card = next((row for row in cards if row["code"] == code), None)
        if not card:
            continue
        note = (
            "기준금액 %.0f USDT 기준 목표 명목 %.0f USDT가 최소 주문 %.0f USDT보다 작아 비중을 0으로 둡니다(체결 불가)."
            % (SIZING_USDT, info["notional"], info["min_notional"])
        )
        if card.get("blocked"):
            card["blocked"] = card["blocked"] + " " + note
        else:
            card["blocked"] = note
    hedge_info["weight"] = float(weights.get(MARKET_HEDGE) or 0.0)
    hedge_info["funding_ann"] = num((marks.get(MARKET_HEDGE) or {}).get("funding_ann"))
    if hedge_info["funding_ann"] is not None:
        funding[MARKET_HEDGE] = hedge_info["funding_ann"]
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
    spy_rets = (
        market_hedge.monthly_returns(market, returns["ends"]) if returns else None
    )
    blocks = rate_mod.blocks_at(rates, returns["ends"]) if returns else None
    wf = (
        walk_forward(returns, funding, hedge=spy_rets, rate_blocks=blocks)
        if returns
        else None
    )
    if wf:
        hedge_info["backtest_share"] = wf.get("market_hedge_share")
        hedge_info["backtest_avg"] = wf.get("market_hedge_avg")
    factsheet = build_factsheet(
        wf, mix, weights, mu_raw_map, mu_map, funding, mix_vol, pvol
    )
    factsheet["proxy"] = _proxy_check(
        proxy, sleeves, funding, factsheet.get("path"), market, rates
    )
    if wf:
        factsheet["years"] = _year_returns(wf["order_net"], wf["ends"])
    order_book = factsheet["books"]["order"]
    stance, headline, summary = _stance(gross, cards, base_info)
    if gross >= 0.02:
        summary += " " + hedge_info["note"]
    return {
        "meta": {
            "book": "dream-etf",
            "project": "binance_etf",
            "generated_at": generated_at,
            "asof": asof,
            "stance": stance,
            "headline": headline,
            "summary": summary,
            "gross": gross,
            "net": net,
            "port_vol": pvol,
            "port_mu": order_book["expected_shrunk"],
            "port_net": order_book["net_raw"],
            "port_funding": order_book["funding"],
            "mix_vol": mix_vol,
            "mix_mu": factsheet["books"]["mix"]["expected_raw"],
            "target_vol": TARGET_VOL,
            "gross_cap": GROSS_CAP,
            "max_weight": MAX_WEIGHT,
            "fee_one_way": FEE_ONE_WAY,
            "band": REBALANCE_BAND,
            "market_hedge": hedge_info["weight"],
        },
        "weights": weights,
        "market_hedge": hedge_info,
        "naive_weights": naive,
        "sleeves": cards,
        "rules": RULES,
        "factsheet": factsheet,
        "track": track,
        "review": _review_public(review, review_weight, review_note),
        "risk": {
            "method": "과거 36개월 롱온리 위험균등 → 전망·펀딩 가감 → 한도",
            "sample_start": returns["ends"][-stats["n"]] if stats else None,
            "sample_end": returns["end"] if returns else None,
            "n_months": stats["n"] if stats else 0,
            "lookback": LOOKBACK_MONTHS,
            "codes": list(SLEEVE_ORDER),
            "corr": [
                [corr[left][right] for right in SLEEVE_ORDER] for left in SLEEVE_ORDER
            ],
            "vols": vols,
            "hedge_corr": hedge_corr,
            "hedge_on": base_info["hedge_on"],
            "hedge_corr_full": HEDGE_CORR_FULL,
            "hedge_corr_zero": HEDGE_CORR_ZERO,
            "hedge_scale": base_info.get("hedge_scale", 0.0),
            "rate_gate": rate_info,
            "base_weights": base,
            "mix_weights": mix,
            "risk_contrib": risk_contributions(mix, vols, corr),
        },
    }


def _review_weight(
    track: Optional[Dict[str, Any]], review: Optional[Dict[str, Any]]
) -> Tuple[float, str]:
    """종합 판단 반영 강도. 판단 자체의 실전 기록(1개월 순위 IC)이 쌓이면 그 성적으로 조정한다."""
    if not review:
        return 0.0, "오늘 종합 판단이 없어 반영하지 않았습니다."
    own = ((track or {}).get("review") or {}).get(str(TRACK_H)) or {}
    n = int(own.get("n_dates") or 0)
    ic = num(own.get("ic"))
    if n >= REVIEW_FULL_N and ic is not None:
        if ic <= 0:
            return 0.0, "종합 판단의 1개월 실전 순위 IC가 %+.2f(%d일)라 반영하지 않습니다." % (ic, n)
        return min(
            1.0, REVIEW_WEIGHT + ic
        ), "종합 판단의 1개월 실전 순위 IC %+.2f(%d일)로 반영 강도를 정했습니다." % (ic, n)
    return REVIEW_WEIGHT, "종합 판단 자체의 실전 기록이 %d일뿐이라(%d일 필요) 배수의 절반만 반영합니다." % (
        n,
        REVIEW_FULL_N,
    )


def _review_public(
    review: Optional[Dict[str, Any]], weight: float, note: str
) -> Dict[str, Any]:
    out: Dict[str, Any] = {
        "present": bool(review),
        "weight": weight,
        "weight_note": note,
    }
    if review:
        for key in (
            "date",
            "headline",
            "summary",
            "track_verdict",
            "self_check",
            "cross_checks",
            "portfolio_risks",
            "watch",
        ):
            out[key] = review.get(key)
    return out


def _proxy_check(
    proxy: Optional[Dict[str, Any]],
    sleeves: Dict[str, Dict[str, Any]],
    funding: Dict[str, float],
    path: Optional[Dict[str, Any]],
    market: Optional[Dict[str, Any]] = None,
    rates: Optional[Dict[str, Any]] = None,
) -> Optional[Dict[str, Any]]:
    """같은 규칙을 실제 지수(생존편향 없음)에 돌린 결과. 본 검증 경로에 선도 얹는다."""
    psl = proxy_sleeves(proxy, sleeves)
    returns = monthly_returns(psl) if psl else None
    spy_rets = (
        market_hedge.monthly_returns(market, returns["ends"]) if returns else None
    )
    blocks = rate_mod.blocks_at(rates, returns["ends"]) if returns else None
    wf = (
        walk_forward(returns, funding, hedge=spy_rets, rate_blocks=blocks)
        if returns
        else None
    )
    if not wf:
        return None
    ends = wf["ends"]
    out: Dict[str, Any] = {
        "symbols": PROXY,
        "names": PROXY_NAME,
        "start": wf["start"],
        "end": wf["end"],
        "n_months": len(ends),
        "turnover_yr": wf["turnover_yr"],
        "hedge_share": wf["hedge_share"],
    }
    for key in ("order", "order_net", "mix", "bench"):
        stats = path_stats(wf[key], ends)
        if stats is not None and key != "bench":
            stats["beta"] = _beta(wf[key], wf["bench"])
        out[key] = stats
    # 본 검증과 같은 기간(겹치는 달)만 다시 잰 값: 바스켓과 지수의 차이를 같은 잣대로 본다.
    if path and path.get("months"):
        months = path["months"]
        pmonths = [wf["start"]] + ends
        for key in ("order", "mix"):
            path["proxy_" + key] = align(months, pmonths, _wealth(wf[key]))
        start = months[0]
        idx = [i for i, m in enumerate(ends) if m > start]
        if idx:
            sub_ends = [ends[i] for i in idx]
            out["same_period"] = {
                key: path_stats([wf[key][i] for i in idx], sub_ends)
                for key in ("order", "mix")
            }
            out["same_period"]["start"] = start
    out["years"] = _year_returns(wf["order_net"], ends)
    return out


def _year_returns(
    rets: List[float], ends: List[str], years: Tuple[str, ...] = ("2008", "2022")
) -> Dict[str, Optional[float]]:
    """헤지펀드 비교용 달력연도 수익(보유비용 차감). 12개월이 다 있는 해만."""
    out: Dict[str, Optional[float]] = {}
    for year in years:
        picked = [r for r, m in zip(rets, ends) if m[:4] == year]
        if len(picked) < 12:
            out[year] = None
            continue
        level = 1.0
        for value in picked:
            level *= 1.0 + value
        out[year] = level - 1.0
    return out


RULES = [
    "거래 대상은 바이낸스 선물 DRAM·ARTY·XBI·XLE·XLP(필수소비재)·XAU(금)·BTC(비트코인)·TMF 여덟 상품과, 시장 헤지용 SPY(S&P500) 숏뿐입니다. 여덟 상품은 롱 또는 0(현금)만 하고 숏하지 않습니다. XLE는 2026-12-01, XAU는 2026-12-03, BTC는 2026-12-06, XLP는 2026-12-24에 추가했습니다. XLP는 바이낸스에 선물이 없어 코카콜라(KO) 50%·월마트(WMT) 25%·코스트코(COST) 25%로 대신 담습니다. 금과 비트코인은 분산 상품으로, TMF 같은 상관 조건 없이 다른 상품과 같은 위험 예산을 받고 펀딩 비용만큼 줄어듭니다. 비트코인은 흔들림이 커서 위험균등에서 비중이 작게 나오고, 이력이 2014년부터라 과거 검증에서는 36개월 자료가 찬 2017년 말부터만 들어갑니다.",
    "기본 비중은 최근 3년 월간 수익의 흔들림과 ‘같이 움직이는 정도’를 보고, 위험이 비슷해지도록 나눕니다. 매일 다시 계산합니다.",
    "TMF는 주식이 빠질 때 오르는 보험 상품입니다. 최근 3년 주식과 반대로 움직일수록(상관 −0.2 이하) 보험 비중을 키우고, 같이 움직이면(상관 +0.1 이상) 담지 않습니다. 그 사이는 비례합니다.",
    "각 분석 사이트의 전망은 비중을 0.4~1.6배 사이에서만 늘리거나 줄입니다. 얼마나 반영할지는 기록 검증으로 정합니다: 과거 재현(백테스트) 예측력이 0 이하면 조정을 절반으로, 실전 기록(사이트가 실제로 낸 전망을 1주~1년 뒤 채점)이 쌓이기 전(1개월 겹치지 않는 표본 20개 미만)에는 반영 비율을 한 번 더 절반으로 줄입니다. 실전 80% 구간 적중이 55% 미만·97% 초과면 절반, 실전 방향 적중이 45% 미만이면 0입니다.",
    "매일 07:00 별도의 독립 종합 판단이 여덟 사이트 분석을 비판적으로 검토합니다(기록 검증, 내적 일관성, 핵심 주장 사실 확인, 사이트 간 충돌). 판단은 상품별 배수(0.6~1.3)만 내고 비중을 직접 정하지 않습니다. 판단 자체의 실전 기록이 12일 쌓이기 전에는 배수의 절반만, 그 뒤에는 순위 IC가 0 이하면 반영하지 않습니다.",
    "선물을 들고 내는 보유비용(펀딩)이 크면 비중을 줄입니다(조정 배수 0~1.2). 전망 조정과 비용 조정을 합쳐 1.6배를 넘기지 않습니다. (가정 수익÷위험 %.1f 기준)"
    % PRIOR_SHARPE,
    "추세 이탈(2026-12-06~): 직전 달 말 기준 10개월 수익이 마이너스인 상품은 비중을 2.5%만 남기고 나머지는 현금으로 둡니다(다른 상품으로 옮기지 않음, 2.5% 하한은 반등을 덜 놓치려는 것으로 지수 대용 검증에서 샤프 0.95→0.98, 최대 낙폭 −11.7%→−13.6%). 플러스로 돌아서면 다시 담습니다. 2003~2026년 검증(사이트 이력)에서 연수익 16.3%→13.0%, 수익÷위험은 거의 같고(1.22→1.21), 최대 낙폭이 −25.2%→−12.1%, 2022년 1~10월 손실이 −24.9%→−7.5%로 줄었습니다. 실제 지수로 돌린 검증에서도 최대 낙폭 −23.5%→−13.4%입니다. 대가는 빠졌다 바로 반등하는 장(2011년 등)에서 반등을 놓치는 것입니다. 다만 주식 5종이 10개월 −20% 이하로 깊게 빠진 뒤 최근 3개월이 플러스로 돌아서면 공포 바닥 반등을 덜 놓치도록 일찍 다시 담습니다(조기 재진입, 지수 대용 검증에서 최대 낙폭 −13.4%→−11.7%).",
    "금리 추세 조건(2026-12-06~): 직전 달 말 기준 미국 10년물 금리가 12개월 동안 0.25%p 이상 올랐으면 TMF(장기채 3배)를 담지 않습니다. 금리 급등기(2022년)에 TMF가 크게 빠지는 것을 막기 위한 것이고, 폭락장에서는 보통 금리가 내려 이 조건이 꺼지므로 위기 헤지 역할은 남습니다. 2003~2026년 실제 지수 검증에서 수익÷위험은 같고(0.98), 최대 낙폭 −13.6%→−11.0%, 2022년 손실 −11.2%→−6.3%로 줄었습니다.",
    "시장 헤지: 직전 달 말 기준 SPY 10개월 수익이 마이너스(미국장 하락 추세)면 추세 이탈 뒤 남은 주식 5종(DRAM·ARTY·XBI·XLE·XLP) 비중 합만큼 SPY를 숏하고, 플러스면 끕니다. 2003~2026년 검증에서 수익은 거의 같고(연 17.5%→17.4%) 최대 낙폭이 −27.7%→−21.9%로 줄었습니다. 효과는 2008년 같은 큰 하락장에 몰려 있어 평소에는 꺼져 있습니다. 개별 상품을 숏하는 방식은 검증에서 오히려 나빠 쓰지 않습니다.",
    "조정이 끝난 뒤 한 상품 비중은 최대 25%까지만 담습니다(2026-12-13~, 넘는 분은 현금). 총노출·연 흔들림 축소 한도는 해제되어 있습니다. 기준금액×비중이 그 상품 최소 주문보다 작으면 목표를 0으로 둡니다(예: BTC 최소 약 50 USDT). 이전 운용 기록·손익 곡선은 이어서 표시합니다.",
    "목표와 지금 보유의 차이가 아주 작으면(지갑의 1%p 또는 최소 주문 금액 미만) 거래하지 않습니다. 목표가 0이면 항상 닫습니다.",
    "호가 간격이 너무 넓거나(30bp 초과), 선물 가격과 ETF 가격 차이가 5%를 넘거나, 주문이 하루 거래대금의 5%를 넘으면 그 주문은 건너뜁니다.",
    "위 규칙은 1999년부터 매달 ‘그때까지 알 수 있던 자료만’으로 다시 돌려 검증합니다. 구성종목으로 만든 가상지수는 살아남은 종목만 담아 과거가 좋게 보일 수 있어, 같은 규칙을 실제 시장 지수에도 함께 보여 줍니다. 사이트 전망으로 비중을 조정한 효과는 과거 기록이 없어 검증에서 빠집니다.",
    "화면의 기대수익은 상품별 장기 평균(바스켓 장기 연복리의 절반, 0~15%)을 기본으로 두고, 사이트 전망은 예측력 점수만큼만 그 값에서 벗어나게 합니다. 여기서 펀딩을 뺀 값이 ‘비용 반영 기대’입니다. 이 값은 표시용이며 비중 계산에는 쓰지 않습니다.",
    "전망 숫자만 따라간 단순 비중은 비교용으로만 보여 주고, 실제 주문에는 쓰지 않습니다.",
]


def _blurb(card: Dict[str, Any]) -> str:
    parts = []
    if card["headline"]:
        parts.append(card["headline"])
    parts.append(
        "6개월 기대 %+.1f%%, 12개월 기대 %+.1f%%를 연 %+.1f%%로 환산했고, 펀딩 %+.1f%%를 빼면 %+.1f%%입니다."
        % (
            card["exp6"] * 100,
            card["exp12"] * 100,
            card["mu_raw"] * 100,
            card["funding_ann"] * 100,
            card["net_raw"] * 100,
        )
    )
    parts.append("변동성은 연 %.0f%%로 봅니다." % (card["vol"] * 100))
    if card.get("ann_return") is not None:
        parts.append(
            "최근 36개월 바스켓 수익은 연 %+.0f%%, 나머지와 평균 상관은 %+.2f입니다."
            % (card["ann_return"] * 100, card.get("avg_corr") or 0)
        )
    parts.append(
        "위험균등 %.0f%%에 전망 %.2f배 × 펀딩 %.2f배 = %.2f배를 곱해 구성 %.0f%%, 한도 뒤 주문 비중 %.1f%%입니다."
        % (
            card["base_weight"] * 100,
            card["tilt"],
            card["carry"],
            card["multiplier"],
            card["mix_weight"] * 100,
            card["weight"] * 100,
        )
    )
    parts.extend(card["notes"])
    if card["blocked"]:
        parts.append(card["blocked"])
    if card["basis"] is not None and abs(card["basis"]) >= 0.01:
        parts.append("바이낸스 마크가 ETF 가격 대비 %+.2f%%입니다." % (card["basis"] * 100))
    return " ".join(parts)


def _stance(
    gross: float, cards: List[Dict[str, Any]], base_info: Dict[str, Any]
) -> Tuple[str, str, str]:
    if gross < 0.02:
        missing = [c["code"] for c in cards if c["stale"]]
        detail = "분석이 비어 비중을 두지 않습니다."
        if missing:
            detail = "%s 분석이 3일을 넘겼거나 비어 있습니다." % ", ".join(missing)
        return ("관망", "현금을 유지합니다", detail)
    hedge = (
        (
            "TMF를 헤지로 함께 담았습니다."
            if base_info.get("hedge_scale", 1.0) >= 1.0
            else "TMF는 주식과 상관이 0 근처라 위험 예산의 %.0f%%만 담았습니다."
            % (base_info.get("hedge_scale", 0) * 100)
        )
        if base_info["hedge_on"]
        else (
            "TMF는 10년물 금리가 12개월 동안 올라 금리 상승기라 이번에는 담지 않았습니다."
            if base_info.get("rate_block")
            else "TMF는 최근 주식과 같이 움직여 이번에는 담지 않았습니다."
        )
    )
    old = [
        "%s %d일 전" % (c["code"], c["age_days"])
        for c in cards
        if c.get("age_days") and not c["stale"]
    ]
    late = (
        " 오늘 갱신되지 않은 전망이 있습니다(%s). 3일까지는 그대로 쓰고, 넘기면 비중을 0으로 둡니다." % ", ".join(old)
        if old
        else ""
    )
    return (
        "운용",
        "위험균등에 전망·펀딩을 가감한 구성입니다",
        "과거 36개월 변동성·상관으로 위험균등 비중을 만들고, 각 사이트 전망과 펀딩 비용으로 그 비중만 늘리거나 줄였습니다. "
        + hedge
        + " 한 상품은 최대 %.0f%%까지만 담고, 기준금액으로 최소 주문을 못 채우면 그 목표는 0으로 둡니다."
        % (MAX_WEIGHT * 100)
        + late,
    )
