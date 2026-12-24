"""배분 규칙이 점예측을 그대로 사지 않는지 확인한다."""
from __future__ import annotations

import json
import math
import os
import sys
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from engine.credentials import parse_env_file  # noqa: E402
from engine.rebalance import (  # noqa: E402
    check_book,
    floor_step,
    limit_price,
    min_equity,
    order_cap,
    sizing_base,
    target_orders,
)
from pipeline.backtest import walk_forward  # noqa: E402
from pipeline.config import (
    EQUITY_SLEEVES,
    MAX_WEIGHT,
    SIZING_USDT,
    TREND_EXIT_FLOOR,
)  # noqa: E402
from pipeline.risk import (  # noqa: E402
    base_allocation,
    drop_untradeable,
    monthly_returns,
    risk_contributions,
    window_stats,
)
from pipeline.signals import carry_multiplier, funding_estimate  # noqa: E402
from pipeline.book import (  # noqa: E402
    SLEEVE_ORDER,
    SYMBOLS,
    annual_mu,
    apply_mark,
    build_book,
    build_factsheet,
    equal_risk_weights,
    new_ledger,
    path_stats,
    port_vol,
    risk_grade,
    scale_weights,
)


def _sleeve(
    exp6,
    exp12,
    ic,
    vol=0.30,
    n_eval=40,
    cover=0.80,
    bias=0.0,
    pred=0.10,
    real=0.10,
    w_prior=0.4,
    price=100.0,
    date="2026-11-29",
    dd50=0.01,
    headline="테스트",
):
    # 6개월 10~90% 폭이 vol 과 비슷하도록 가격을 벌린다.
    sigma6 = vol / math.sqrt(2.0)
    width = math.exp(1.28155156554 * sigma6)
    return {
        "meta": {
            "etf": "X",
            "etf_name": "Test",
            "date": date,
            "price": price,
            "analysis_date": date,
        },
        "analysis": {
            "headline": headline,
            "summary": "요약",
            "regime": "테스트",
            "industry_score": 0,
        },
        "horizons": [
            {
                "h": 6,
                "exp_return": exp6,
                "prob_up": 0.6,
                "prob_loss_30": 0.05,
                "prob_dd_50": dd50,
                "p10": price / width,
                "p90": price * width,
            },
            {
                "h": 12,
                "exp_return": exp12,
                "prob_up": 0.6,
                "prob_loss_30": 0.1,
                "prob_dd_50": 0.05,
            },
        ],
        "model": {
            "ensemble": {
                "12": {
                    "ic_ens": ic,
                    "w_prior": w_prior,
                    "oos_mean_pred_ann": pred,
                    "oos_mean_real_ann": real,
                }
            }
        },
        "backtest": {
            "by_horizon": [
                {
                    "m": 12,
                    "model": {
                        "ic": ic,
                        "dir_hit": 0.55,
                        "bias": bias,
                        "cover80": cover,
                        "n": 100,
                    },
                }
            ]
        },
        "basket": {"vol_ann": vol, "cycle": {"phase": "테스트"}},
        "track_record": {"n_evaluated": n_eval},
    }


def _marks(funding=None):
    return {
        code: {"mark": 100.0, "funding_ann": (funding or {}).get(code, 0.0)}
        for code in SLEEVE_ORDER
    }


def _history(hedge=-0.6, months=130, late=None):
    """주식 공통 요인 + 개별 잡음. TMF 는 공통 요인에 hedge 만큼 실린다. late={code: 시작 달 인덱스}."""
    late = late or {}
    out = {code: [] for code in SLEEVE_ORDER}
    levels = {code: 100.0 for code in SLEEVE_ORDER}
    for t in range(months):
        year = 2016 + t // 12
        month = t % 12 + 1
        factor = 0.05 * math.sin(t * 1.7) + 0.03 * math.cos(t * 0.6)
        rets = {
            "DRAM": 0.008 + 1.2 * factor + 0.03 * math.sin(t * 2.9),
            "ARTY": 0.007 + 1.0 * factor + 0.03 * math.cos(t * 3.7),
            "XBI": 0.005 + 0.8 * factor + 0.04 * math.sin(t * 5.3 + 1.0),
            "XLE": 0.006 + 0.2 * factor + 0.04 * math.cos(t * 2.3 + 0.5),
            "XLP": 0.005 + 0.3 * factor + 0.03 * math.sin(t * 4.7 + 0.2),
            "XAU": 0.006 + 0.05 * factor + 0.04 * math.sin(t * 3.1 + 0.7),
            "BTC": 0.010 + 0.6 * factor + 0.12 * math.sin(t * 1.3 + 0.4),
            "TMF": 0.002 + hedge * factor + 0.03 * math.cos(t * 4.1 + 2.0),
        }
        for code in SLEEVE_ORDER:
            levels[code] *= 1.0 + rets[code]
            if code in late and t < late[code]:
                continue
            out[code].append({"d": "%04d-%02d-28" % (year, month), "v": levels[code]})
    return out


def _with_history(sleeves, hedge=-0.6):
    hist = _history(hedge)
    out = {}
    for code, raw in sleeves.items():
        copy = dict(raw)
        copy["history_basket"] = hist[code]
        out[code] = copy
    return out


def _no_trend_exit(sleeve, asof, months=10, **kw):
    return {"trail": 0.1, "month": "", "lookback": months, "exit": False}


_TREND_PATCH = mock.patch("pipeline.book.sleeve_trail", _no_trend_exit)


def setUpModule():
    # 합성 이력은 사인파라 10개월 수익이 자주 음수다. 추세 이탈과 무관한 장부 시험에서는 끄고,
    # 추세 이탈은 아래 전용 시험에서 따로 본다.
    _TREND_PATCH.start()


def tearDownModule():
    _TREND_PATCH.stop()


class BookTests(unittest.TestCase):
    def test_negative_ic_is_flat_even_if_forecast_is_large(self):
        sleeves = _with_history(
            {code: _sleeve(0.20, 0.25, ic=-0.05) for code in SLEEVE_ORDER}
        )
        book = build_book(sleeves, _marks(), "2026-11-29", "2026-11-29T18:00")
        self.assertEqual(book["meta"]["stance"], "운용")
        self.assertTrue(book["risk"]["hedge_on"])
        self.assertGreater(book["meta"]["gross"], 0.05)
        self.assertLessEqual(book["meta"]["port_vol"], 1.0 + 1e-9)
        self.assertTrue(all(book["weights"][c] > 0 for c in SLEEVE_ORDER))
        self.assertTrue(all(card["skill"] == 0 for card in book["sleeves"]))

    def test_missing_ic_with_full_prior_is_flat(self):
        raw = _sleeve(0.08, 0.08, ic=None, w_prior=1.0)
        raw["model"]["ensemble"]["12"]["ic_ens"] = None
        sleeves = {code: raw for code in SLEEVE_ORDER}
        book = build_book(sleeves, _marks(), "2026-11-29", "2026-11-29T18:00")
        self.assertGreater(book["weights"]["DRAM"], 0.0)
        self.assertIn("사전값", book["sleeves"][0]["notes"][0])

    def test_small_edge_after_haircut_stays_cash(self):
        # IC는 약하게 플러스지만 기대가 작다.
        sleeves = _with_history(
            {code: _sleeve(0.03, 0.04, ic=0.05, n_eval=40) for code in SLEEVE_ORDER}
        )
        book = build_book(sleeves, _marks(), "2026-11-29", "2026-11-29T18:00")
        self.assertEqual(book["meta"]["stance"], "운용")
        self.assertTrue(all(book["weights"][c] > 0 for c in SLEEVE_ORDER))

    def test_strong_edge_gets_a_capped_long(self):
        quiet = _sleeve(0.0, 0.0, ic=-0.1)
        strong = _sleeve(
            0.15,
            0.18,
            ic=0.30,
            vol=0.30,
            n_eval=40,
            cover=0.80,
            bias=0.0,
            pred=0.12,
            real=0.11,
        )
        sleeves = {code: quiet for code in SLEEVE_ORDER}
        sleeves["ARTY"] = strong
        book = build_book(sleeves, _marks(), "2026-11-29", "2026-11-29T18:00")
        self.assertGreater(book["weights"]["ARTY"], book["weights"]["DRAM"])
        self.assertLessEqual(book["weights"]["ARTY"], 1.0)
        self.assertGreater(book["weights"]["DRAM"], 0.0)
        self.assertEqual(book["meta"]["stance"], "운용")
        self.assertLessEqual(book["meta"]["port_vol"], 1.0 + 1e-9)
        self.assertLessEqual(book["meta"]["gross"], 1.0 + 1e-9)

    def test_negative_forecast_does_not_open_a_short(self):
        bear = _sleeve(-0.20, -0.15, ic=0.30, n_eval=40, pred=-0.10, real=-0.08)
        sleeves = {code: _sleeve(0.0, 0.0, ic=-0.2) for code in SLEEVE_ORDER}
        sleeves["TMF"] = bear
        book = build_book(sleeves, _marks(), "2026-11-29", "2026-11-29T18:00")
        self.assertGreaterEqual(book["weights"]["TMF"], 0.0)
        self.assertLess(book["weights"]["TMF"], book["weights"]["DRAM"])
        self.assertLess(book["naive_weights"]["TMF"], 0.0)

    def test_stale_sleeve_is_zero(self):
        sleeves = {
            code: _sleeve(0.20, 0.20, ic=0.4, date="2026-11-20")
            for code in SLEEVE_ORDER
        }
        book = build_book(sleeves, _marks(), "2026-11-29", "2026-11-29T18:00")
        self.assertTrue(all(book["weights"][c] == 0 for c in SLEEVE_ORDER))
        self.assertTrue(all(card["stale"] for card in book["sleeves"]))

    def test_level_disagreement_shrinks_skill(self):
        bad = _sleeve(0.20, 0.20, ic=0.25, pred=0.15, real=-0.05, n_eval=40)
        good = _sleeve(0.20, 0.20, ic=0.25, pred=0.12, real=0.10, n_eval=40)
        self.assertLess(
            build_book(
                {
                    "DRAM": bad,
                    "ARTY": good,
                    "XBI": good,
                    "XLE": good,
                    "XLP": good,
                    "XAU": good,
                    "BTC": good,
                    "TMF": good,
                },
                _marks(),
                "2026-11-29",
                "t",
            )["sleeves"][0]["skill"],
            build_book(
                {
                    "DRAM": good,
                    "ARTY": good,
                    "XBI": good,
                    "XLE": good,
                    "XLP": good,
                    "XAU": good,
                    "BTC": good,
                    "TMF": good,
                },
                _marks(),
                "2026-11-29",
                "t",
            )["sleeves"][0]["skill"],
        )

    def test_scale_weights_caps_single_name(self):
        share = 1.0 / len(SLEEVE_ORDER)
        weights = {code: share for code in SLEEVE_ORDER}
        vols = {code: 0.50 for code in SLEEVE_ORDER}
        scaled = scale_weights(weights, vols)
        # 균등(약 14%)은 종목 상한 25% 안이라 그대로다.
        self.assertAlmostEqual(sum(abs(v) for v in scaled.values()), 1.0, places=6)
        for code in SLEEVE_ORDER:
            self.assertAlmostEqual(scaled[code], share, places=6)
        fat = {code: 0.0 for code in SLEEVE_ORDER}
        fat["XLE"] = 0.40
        fat["ARTY"] = 0.60
        capped = scale_weights(fat, vols)
        self.assertAlmostEqual(capped["XLE"], MAX_WEIGHT)
        self.assertAlmostEqual(capped["ARTY"], MAX_WEIGHT)
        self.assertLess(sum(abs(v) for v in capped.values()), 1.0)

    def test_drop_untradeable_zeroes_sub_min_notional(self):
        weights = {code: 0.0 for code in SLEEVE_ORDER}
        weights["BTC"] = 0.025  # 1000×2.5%=25 < BTC 최소 50
        weights["XAU"] = 0.025  # 25 >= XAU 최소 5 → 유지
        weights["SPY"] = -0.003  # 3 < 5 → 0
        out = drop_untradeable(weights, SIZING_USDT)
        self.assertEqual(out["weights"]["BTC"], 0.0)
        self.assertAlmostEqual(out["weights"]["XAU"], 0.025)
        self.assertEqual(out["weights"]["SPY"], 0.0)
        self.assertIn("BTC", out["dropped"])
        self.assertNotIn("XAU", out["dropped"])

    def test_ledger_marks_pnl_and_replaces_same_day(self):
        ledger = new_ledger(10000)
        weights = {code: 0.0 for code in SLEEVE_ORDER}
        weights["ARTY"] = 0.10
        apply_mark(
            ledger, "2026-11-28", weights, {c: 100.0 for c in SLEEVE_ORDER}, "운용"
        )
        self.assertAlmostEqual(ledger["days"][0]["fee"], 1000 * 0.0004, places=6)
        apply_mark(
            ledger, "2026-11-29", weights, {c: 110.0 for c in SLEEVE_ORDER}, "운용"
        )
        # 명목 약 1000이 10% 오르고, 비중 유지라 추가 매수 수수료가 있다.
        self.assertGreater(ledger["days"][-1]["market_pnl"], 90)
        self.assertEqual(len(ledger["days"]), 2)
        apply_mark(
            ledger, "2026-11-29", weights, {c: 110.0 for c in SLEEVE_ORDER}, "운용"
        )
        self.assertEqual(len(ledger["days"]), 2)

    def test_annual_mu_compounds_six_month_return(self):
        self.assertAlmostEqual(annual_mu(0.0, 0.0), 0.0)
        # 6개월 +10%는 복리로 약 +21%이지만, 12개월 기대 0과 65:35로 섞으면 그 아래다.
        blended = annual_mu(0.10, 0.0)
        self.assertGreater(blended, 0.13)
        self.assertLess(blended, 0.21)

    def test_order_rounding(self):
        self.assertEqual(floor_step(1.239, 0.01), 1.23)
        self.assertEqual(floor_step(0.009, 0.01), 0.0)
        buy = float(limit_price(100, "BUY", 0.01))
        sell = float(limit_price(100, "SELL", 0.01))
        self.assertGreater(buy, 100)
        self.assertLess(sell, 100)

    def test_uncorrelated_risk_parity_matches_inverse_vol(self):
        vols = {code: 0.40 for code in SLEEVE_ORDER}
        vols["DRAM"] = 0.20
        corr = {
            left: {right: (1.0 if left == right else 0.0) for right in SLEEVE_ORDER}
            for left in SLEEVE_ORDER
        }
        weights = equal_risk_weights(vols, corr)
        inv = {code: 1.0 / vol for code, vol in vols.items()}
        self.assertAlmostEqual(
            weights["DRAM"], inv["DRAM"] / sum(inv.values()), places=2
        )
        self.assertAlmostEqual(sum(weights.values()), 1.0, places=6)

    def test_risk_parity_converges_with_negative_correlation(self):
        vols = {
            "DRAM": 0.45,
            "ARTY": 0.40,
            "XBI": 0.35,
            "XLE": 0.25,
            "XLP": 0.15,
            "XAU": 0.18,
            "BTC": 0.70,
            "TMF": 0.50,
        }
        corr = {
            "DRAM": {
                "DRAM": 1.0,
                "ARTY": 0.7,
                "XBI": 0.4,
                "XLE": 0.1,
                "XLP": 0.1,
                "XAU": 0.0,
                "BTC": 0.4,
                "TMF": -0.4,
            },
            "ARTY": {
                "DRAM": 0.7,
                "ARTY": 1.0,
                "XBI": 0.4,
                "XLE": 0.0,
                "XLP": 0.2,
                "XAU": 0.05,
                "BTC": 0.45,
                "TMF": -0.3,
            },
            "XBI": {
                "DRAM": 0.4,
                "ARTY": 0.4,
                "XBI": 1.0,
                "XLE": 0.1,
                "XLP": 0.2,
                "XAU": -0.05,
                "BTC": 0.3,
                "TMF": -0.2,
            },
            "XLE": {
                "DRAM": 0.1,
                "ARTY": 0.0,
                "XBI": 0.1,
                "XLE": 1.0,
                "XLP": 0.2,
                "XAU": 0.1,
                "BTC": 0.1,
                "TMF": -0.1,
            },
            "XLP": {
                "DRAM": 0.1,
                "ARTY": 0.2,
                "XBI": 0.2,
                "XLE": 0.2,
                "XLP": 1.0,
                "XAU": 0.1,
                "BTC": 0.1,
                "TMF": -0.1,
            },
            "XAU": {
                "DRAM": 0.0,
                "ARTY": 0.05,
                "XBI": -0.05,
                "XLE": 0.1,
                "XLP": 0.1,
                "XAU": 1.0,
                "BTC": 0.1,
                "TMF": 0.2,
            },
            "BTC": {
                "DRAM": 0.4,
                "ARTY": 0.45,
                "XBI": 0.3,
                "XLE": 0.1,
                "XLP": 0.1,
                "XAU": 0.1,
                "BTC": 1.0,
                "TMF": -0.1,
            },
            "TMF": {
                "DRAM": -0.4,
                "ARTY": -0.3,
                "XBI": -0.2,
                "XLE": -0.1,
                "XLP": -0.1,
                "XAU": 0.2,
                "BTC": -0.1,
                "TMF": 1.0,
            },
        }
        weights = equal_risk_weights(vols, corr)
        contrib = risk_contributions(weights, vols, corr)
        for code in SLEEVE_ORDER:
            self.assertAlmostEqual(contrib[code], 1.0 / len(SLEEVE_ORDER), places=6)

    def test_tmf_only_when_it_hedges(self):
        base = {code: _sleeve(0.05, 0.05, ic=0.1) for code in SLEEVE_ORDER}
        hedged = build_book(_with_history(base, -0.6), _marks(), "2026-11-29", "t")
        joined = build_book(_with_history(base, 0.8), _marks(), "2026-11-29", "t")
        self.assertLess(hedged["risk"]["hedge_corr"], 0)
        self.assertGreater(hedged["weights"]["TMF"], 0)
        self.assertGreater(joined["risk"]["hedge_corr"], 0)
        self.assertEqual(joined["weights"]["TMF"], 0)
        self.assertIn("헤지", joined["sleeves"][SLEEVE_ORDER.index("TMF")]["blocked"])
        # 금은 헤지 조건과 무관한 일반 슬리브: TMF 가 빠져도 위험 예산을 받는다.
        self.assertGreater(joined["weights"]["XAU"], 0)
        self.assertIsNone(joined["sleeves"][SLEEVE_ORDER.index("XAU")]["blocked"])

    def test_gold_sleeve_reads_dream_gold_and_trades_xauusdt(self):
        from pipeline.config import PAGES, SOURCES, SYMBOLS

        self.assertEqual(SYMBOLS["XAU"], "XAUUSDT")
        self.assertEqual(
            SOURCES["XAU"], "https://dream-xau.vercel.app/data/latest.json"
        )
        self.assertEqual(PAGES["XAU"], "https://dream-xau.vercel.app/")
        self.assertEqual(
            SOURCES["XLE"], "https://dream-xle.vercel.app/data/latest.json"
        )

    def test_btc_sleeve_reads_dream_btc_and_trades_btcusdt(self):
        from pipeline.config import LATE_SLEEVES, PAGES, SOURCES, SYMBOLS

        self.assertEqual(SYMBOLS["BTC"], "BTCUSDT")
        self.assertEqual(
            SOURCES["BTC"], "https://dream-btc.vercel.app/data/latest.json"
        )
        self.assertEqual(PAGES["BTC"], "https://dream-btc.vercel.app/")
        self.assertIn("BTC", LATE_SLEEVES)
        self.assertNotIn("BTC", EQUITY_SLEEVES)

    def test_late_sleeve_keeps_full_history_and_waits_for_window(self):
        # BTC 이력이 60번째 달부터만 있어도 공통 기간은 다른 슬리브 기준으로 유지된다.
        base = {code: _sleeve(0.05, 0.05, ic=0.1) for code in SLEEVE_ORDER}
        hist = _history(late={"BTC": 60})
        sleeves = {}
        for code, raw in base.items():
            copy = dict(raw)
            copy["history_basket"] = hist[code]
            sleeves[code] = copy
        returns = monthly_returns(sleeves)
        self.assertEqual(len(returns["ends"]), 129)
        self.assertEqual(returns["avail"]["BTC"], 60)
        self.assertEqual(returns["avail"]["DRAM"], 0)
        self.assertTrue(all(v == 0.0 for v in returns["simple"]["BTC"][:60]))
        # 창이 다 차기 전(인덱스 < 60+36)에는 BTC 비중 0, 그 뒤에는 위험 예산을 받는다.
        wf = walk_forward(returns)
        w = wf["weight_avg"]["BTC"]
        self.assertGreater(w, 0.0)
        early = window_stats(returns["simple"], 80, 36, returns["avail"])
        self.assertEqual(early["vol"]["BTC"], 0.0)
        self.assertIsNone(early["ann_return"]["BTC"])
        late = window_stats(returns["simple"], 120, 36, returns["avail"])
        self.assertGreater(late["vol"]["BTC"], 0.0)
        self.assertEqual(
            base_allocation(early["vol"], early["corr"], early["hedge_corr"])[
                "weights"
            ]["BTC"],
            0.0,
        )
        book = build_book(sleeves, _marks(), "2026-11-29", "t")
        self.assertGreater(book["weights"]["BTC"], 0.0)

    def test_coarse_lot_rounds_to_nearest_step(self):
        # BTCUSDT: 0.001 BTC(약 43 USDT) 단위, 최소 주문 50 USDT. 목표 70 USDT 를 내림하면 43 USDT 라 주문이 막힌다.
        specs = {
            SYMBOLS[c]: {
                "step": 0.01,
                "min_qty": 0.01,
                "tick": 0.01,
                "min_notional": 5.0,
            }
            for c in SLEEVE_ORDER
        }
        specs["BTCUSDT"] = {
            "step": 0.001,
            "min_qty": 0.001,
            "tick": 0.1,
            "min_notional": 50.0,
        }
        market = {
            s: {"mark": 100.0, "bid": 99.99, "ask": 100.01, "quote_volume": 1e9}
            for s in specs
        }
        market["BTCUSDT"] = {
            "mark": 43000.0,
            "bid": 42999.9,
            "ask": 43000.1,
            "quote_volume": 1e10,
        }
        weights = {c: 0.0 for c in SLEEVE_ORDER}
        weights["BTC"] = 0.07
        book = {"weights": weights, "sleeves": []}
        orders = {
            o["symbol"]: o for o in target_orders(book, 1000, {}, 1000, specs, market)
        }
        btc = orders["BTCUSDT"]
        self.assertEqual(btc["action"], "order")
        self.assertAlmostEqual(btc["quantity"], 0.002)
        # 이미 0.002 보유면 차이 16 USDT 가 밴드(50) 안이라 그대로 둔다.
        hold = {
            o["symbol"]: o
            for o in target_orders(book, 1000, {"BTCUSDT": 0.002}, 1000, specs, market)
        }
        self.assertEqual(hold["BTCUSDT"]["action"], "skip")
        # 줄이는 주문은 내림(보유보다 더 팔지 않는다).
        weights["BTC"] = 0.0
        close = {
            o["symbol"]: o
            for o in target_orders(book, 1000, {"BTCUSDT": 0.002}, 1000, specs, market)
        }
        self.assertAlmostEqual(close["BTCUSDT"]["quantity"], 0.002)
        self.assertTrue(close["BTCUSDT"]["reduceOnly"])

    def _xlp_setup(self):
        from pipeline.config import TRADE_SYMBOLS

        specs = {
            s: {"step": 0.01, "min_qty": 0.01, "tick": 0.01, "min_notional": 5.0}
            for s in TRADE_SYMBOLS
        }
        market = {
            s: {"mark": 100.0, "index": 100.0, "bid": 99.99, "ask": 100.01, "quote_volume": 1e7}
            for s in TRADE_SYMBOLS
        }
        weights = {c: 0.0 for c in SLEEVE_ORDER}
        weights["XLP"] = 0.20
        # 카드 가격(88)은 XLP 값이라 개별 종목 괴리 검사에 쓰이면 안 된다.
        book = {
            "weights": weights,
            "sleeves": [{"code": "XLP", "mark": 88.0, "etf_price": 88.0}],
        }
        return specs, market, weights, book

    def test_xlp_splits_into_three_contracts(self):
        from engine.rebalance import ALLOW

        self.assertNotIn("XLPUSDT", ALLOW)
        specs, market, weights, book = self._xlp_setup()
        orders = target_orders(book, 1000, {}, 1000, specs, market)
        got = {o["symbol"]: o["notional"] for o in orders if o["action"] == "order"}
        self.assertEqual(set(got), {"KOUSDT", "WMTUSDT", "COSTUSDT"})
        self.assertAlmostEqual(got["KOUSDT"], 100.0)
        self.assertAlmostEqual(got["WMTUSDT"], 50.0)
        self.assertAlmostEqual(got["COSTUSDT"], 50.0)
        # 가장 작은 몫(5%)이 최소 주문 5 USDT 를 넘으려면 100 USDT.
        self.assertAlmostEqual(min_equity(weights, specs), 100.0)
        # 목표 0 이면 세 계약을 모두 reduce-only 로 닫는다.
        weights["XLP"] = 0.0
        held = {"KOUSDT": 1.0, "WMTUSDT": 0.5, "COSTUSDT": 0.5}
        close = [o for o in target_orders(book, 1000, held, 1000, specs, market) if o["action"] == "order"]
        self.assertEqual({o["symbol"]: o["quantity"] for o in close}, held)
        self.assertTrue(all(o["reduceOnly"] and o["side"] == "SELL" for o in close))

    def test_xlp_leg_basis_guard_uses_own_index(self):
        specs, market, weights, book = self._xlp_setup()
        market["COSTUSDT"]["index"] = 90.0
        orders = {o["symbol"]: o for o in target_orders(book, 1000, {}, 1000, specs, market)}
        self.assertEqual(orders["COSTUSDT"]["reason_code"], "basis")
        self.assertEqual(orders["KOUSDT"]["action"], "order")

    def test_xlp_composite_mark_and_summary(self):
        from engine.rebalance import public_summary
        from pipeline.config import LEG_REF, LEG_REF_PRICE, SLEEVE_LEGS
        from pipeline.run_daily import combine_legs

        self.assertAlmostEqual(sum(s for _, s in SLEEVE_LEGS["XLP"]), 1.0)
        legs = {
            leg + "USDT": {"mark": ref, "index": ref, "funding_ann": 0.04, "funding_raw": 0.04,
                           "funding_n": 90, "quote_volume": 1e6, "spread_bp": 5.0}
            for leg, ref in LEG_REF.items()
        }
        self.assertAlmostEqual(combine_legs("XLP", legs)["mark"], LEG_REF_PRICE["XLP"])
        legs["KOUSDT"]["mark"] *= 1.10
        self.assertAlmostEqual(combine_legs("XLP", legs)["mark"], LEG_REF_PRICE["XLP"] * 1.05)
        self.assertAlmostEqual(combine_legs("XLP", legs)["funding_ann"], 0.04)
        legs["WMTUSDT"]["mark"] = 0.0
        self.assertEqual(combine_legs("XLP", legs)["mark"], 0.0)

        specs, market, weights, book = self._xlp_setup()
        orders = target_orders(book, 1000, {}, 1000, specs, market)
        after = {"KOUSDT": 1.0, "WMTUSDT": 0.5, "COSTUSDT": 0.5}
        view = public_summary(
            "2026-12-25", True, None, book, 1000, after, {s: 100.0 for s in market}, orders, 0
        )
        row = next(r for r in view["rows"] if r["code"] == "XLP")
        self.assertAlmostEqual(row["actual"], 0.20)
        self.assertEqual(row["action"], "order")
        self.assertEqual([leg["code"] for leg in row["legs"]], ["KO", "WMT", "COST"])

    def test_funding_cuts_weight(self):
        sleeves = _with_history(
            {code: _sleeve(0.05, 0.05, ic=0.1) for code in SLEEVE_ORDER}
        )
        free = build_book(sleeves, _marks(), "2026-11-29", "t")
        paid = build_book(sleeves, _marks({"DRAM": 0.10}), "2026-11-29", "t")
        self.assertLess(
            paid["sleeves"][0]["mix_weight"], free["sleeves"][0]["mix_weight"]
        )
        self.assertLess(
            paid["factsheet"]["books"]["mix"]["net_raw"],
            paid["factsheet"]["books"]["mix"]["expected_raw"],
        )
        self.assertAlmostEqual(carry_multiplier(0.08, 0.40), 0.5)
        self.assertEqual(carry_multiplier(0.50, 0.40), 0.0)
        self.assertEqual(carry_multiplier(-0.20, 0.40), 1.2)

    def test_short_funding_history_does_not_count_as_income(self):
        short = funding_estimate([-0.001] * 30, 8.0)
        self.assertEqual(short["ann"], 0.0)
        self.assertLess(short["raw_ann"], 0)
        long = funding_estimate([0.0001] * 90, 8.0)
        self.assertAlmostEqual(long["ann"], 0.0001 * 3 * 365)
        self.assertEqual(funding_estimate([0.01] * 90, 8.0)["ann"], 0.25)

    def test_walk_forward_uses_only_past_months(self):
        sleeves = _with_history(
            {code: _sleeve(0.0, 0.0, ic=0.0) for code in SLEEVE_ORDER}
        )
        returns = monthly_returns(sleeves)
        wf = walk_forward(returns)
        self.assertEqual(len(wf["order"]), len(returns["ends"]) - 36)
        self.assertGreater(wf["exante_vol"], 0.0)
        self.assertLessEqual(wf["exante_vol"], 1.0 + 1e-9)
        # 마지막 달 수익을 바꿔도 그 달 이전 경로는 그대로다.
        bumped = {k: list(v) for k, v in returns["simple"].items()}
        bumped["DRAM"][-1] += 0.5
        wf2 = walk_forward(dict(returns, simple=bumped))
        self.assertEqual(wf["order"][:-1], wf2["order"][:-1])
        self.assertNotEqual(wf["order"][-1], wf2["order"][-1])

    def test_paper_ledger_keeps_drift_inside_band(self):
        ledger = new_ledger(10000)
        weights = {code: 0.0 for code in SLEEVE_ORDER}
        weights["DRAM"] = 0.20
        apply_mark(
            ledger, "2026-11-27", weights, {c: 100.0 for c in SLEEVE_ORDER}, "운용"
        )
        row = apply_mark(
            ledger, "2026-11-28", weights, {c: 102.0 for c in SLEEVE_ORDER}, "운용"
        )
        self.assertEqual(row["fee"], 0.0)
        self.assertEqual(row["held_in_band"], ["DRAM"])
        weights["DRAM"] = 0.0
        row = apply_mark(
            ledger, "2026-11-29", weights, {c: 102.0 for c in SLEEVE_ORDER}, "운용"
        )
        self.assertGreater(row["fee"], 0.0)
        self.assertEqual(row["weights"]["DRAM"], 0.0)

    def test_order_guards(self):
        specs = {
            SYMBOLS[c]: {
                "step": 0.01,
                "min_qty": 0.01,
                "tick": 0.01,
                "min_notional": 5.0,
            }
            for c in SLEEVE_ORDER
        }
        book = {
            "weights": {"DRAM": 0.20, "ARTY": 0.20, "XBI": 0.20, "TMF": 0.0},
            "sleeves": [
                {"code": c, "mark": 100.0, "etf_price": 100.0} for c in SLEEVE_ORDER
            ],
        }
        market = {
            "DRAMUSDT": {
                "mark": 100.0,
                "bid": 99.99,
                "ask": 100.01,
                "quote_volume": 1e7,
            },
            "ARTYUSDT": {"mark": 100.0, "bid": 99.0, "ask": 101.0, "quote_volume": 1e7},
            "XBIUSDT": {
                "mark": 100.0,
                "bid": 99.99,
                "ask": 100.01,
                "quote_volume": 20000.0,
            },
            "TMFUSDT": {
                "mark": 100.0,
                "bid": 99.99,
                "ask": 100.01,
                "quote_volume": 1e7,
            },
        }
        positions = {"DRAMUSDT": 19.5, "ARTYUSDT": 0.0, "XBIUSDT": 0.0, "TMFUSDT": 1.0}
        orders = {
            o["symbol"]: o
            for o in target_orders(book, 10000, positions, 5000, specs, market)
        }
        self.assertEqual(orders["DRAMUSDT"]["reason_code"], "band")
        self.assertEqual(orders["ARTYUSDT"]["reason_code"], "spread")
        self.assertAlmostEqual(orders["XBIUSDT"]["notional"], 1000.0, places=6)
        self.assertTrue(orders["TMFUSDT"]["reduceOnly"])
        small = target_orders(book, 20, {s: 0.0 for s in specs}, 500, specs, market)
        self.assertTrue(all(o["action"] == "skip" for o in small))
        self.assertEqual(min_equity(book["weights"], specs), 25.0)

    def test_new_buy_releases_margin_from_small_reductions(self):
        # 2026-12-03: XAU 를 새로 사는데 다른 슬리브 감액이 각각 밴드(5 USDT) 안이라 증거금이 비지 않아 거절됐다.
        specs = {
            SYMBOLS[c]: {
                "step": 0.001,
                "min_qty": 0.001,
                "tick": 0.01,
                "min_notional": 5.0,
            }
            for c in SLEEVE_ORDER
        }
        market = {
            s: {"mark": 100.0, "bid": 99.99, "ask": 100.01, "quote_volume": 1e7}
            for s in specs
        }
        weights = {c: 0.0 for c in SLEEVE_ORDER}
        weights.update({"DRAM": 0.25, "ARTY": 0.25, "XBI": 0.25, "XAU": 0.25})
        book = {"weights": weights, "sleeves": []}
        # 기존 4종 각 0.21 (21 USDT) → 목표 20 USDT: 1 USDT 씩 감액(밴드 안), XAU 0 → 20 USDT 매수.
        positions = {SYMBOLS[c]: 0.21 for c in ("DRAM", "ARTY", "XBI")}
        orders = target_orders(book, 80, positions, 500, specs, market)
        live = [o for o in orders if o["action"] == "order"]
        self.assertEqual([o["symbol"] for o in live][-1], "XAUUSDT")
        reduces = [o for o in live if o["reduceOnly"]]
        self.assertEqual(len(reduces), 3)
        self.assertTrue(all(o["side"] == "SELL" for o in reduces))
        # 늘리는 주문이 없으면 밴드 안 감액은 그대로 건너뛴다.
        weights["XAU"] = 0.0
        quiet = target_orders(book, 80, positions, 500, specs, market)
        self.assertTrue(all(o["action"] == "skip" for o in quiet))

    def test_live_return_is_chain_linked_when_size_changes(self):
        from engine.live_report import chain_returns

        hist = [
            {"t": "2026-12-01 10:00", "net": 0.0},
            {"t": "2026-12-03 16:00", "net": 3.0},
            {"t": "2026-12-04 10:00", "net": 13.0},
        ]
        bases = [
            {"t": "2026-12-01 09:00", "base": 100.0},
            {"t": "2026-12-03 16:01", "base": 1000.0},
        ]
        cum = chain_returns(hist, bases)
        # 100 기준 +3% 뒤, 1000 기준으로 바뀐 구간부터 +10 USDT = +1% → 구간 수익률의 합 4%
        self.assertAlmostEqual(cum[-1], 0.03 + 0.01, places=9)

    def test_scaled_components_add_up(self):
        from engine.live_report import scaled_returns

        hist = [
            {
                "t": "2026-11-29 20:00",
                "net": 0.0,
                "realized": 0.0,
                "unrealized": 0.0,
                "funding": 0.0,
                "fee": 0.0,
            },
            {
                "t": "2026-12-01 20:00",
                "net": 1.0,
                "realized": 0.0,
                "unrealized": 1.1,
                "funding": -0.02,
                "fee": 0.08,
            },
            {
                "t": "2026-12-04 20:00",
                "net": 10.92,
                "realized": 2.0,
                "unrealized": 9.7,
                "funding": -0.2,
                "fee": 0.58,
            },
        ]
        bases = [
            {"t": "2026-11-29 19:00", "base": 80.0},
            {"t": "2026-12-03 20:49", "base": 1000.0},
        ]
        last = scaled_returns(hist, bases)[-1]
        self.assertAlmostEqual(last["net"], 1.0 / 80 + 9.92 / 1000, places=12)
        self.assertAlmostEqual(
            last["realized"] + last["unrealized"] + last["funding"] - last["fee"],
            last["net"],
            places=12,
        )

    def test_index_continues_when_size_doubles(self):
        from engine.live_report import index_levels

        hist = [
            {"t": "2026-12-01 10:00", "net": 0.0},
            {"t": "2026-12-03 10:00", "net": 2.0},
            {"t": "2026-12-04 22:00", "net": 22.0},
        ]
        bases = [
            {"t": "2026-12-01 09:00", "base": 100.0},
            {"t": "2026-12-04 16:00", "base": 2000.0},
        ]
        levels = index_levels(hist, bases)
        self.assertAlmostEqual(levels[1], 102.0, places=9)  # 규모를 늘려도 과거 값 그대로
        self.assertAlmostEqual(
            levels[2], 102.0 * 1.01, places=9
        )  # 그 뒤 +20 / 2000 = +1%

    def test_sizing_base_respects_margin(self):
        # 지갑이 작으면 기준금액을 증거금 한도까지 낮춘다(히스토리는 유지).
        self.assertAlmostEqual(sizing_base(41.64, "", 2), 41.64 * 2 * 0.95, places=6)
        self.assertEqual(sizing_base(500.0, "", 2), 500.0)
        self.assertAlmostEqual(sizing_base(41.64, "", 1), 41.64 * 0.95, places=6)
        self.assertAlmostEqual(sizing_base(41.64, "300", 2), 41.64 * 2 * 0.95, places=6)

    def test_book_check_rejects_old_or_oversized_book(self):
        good = {
            "meta": {"asof": "2026-11-29"},
            "weights": {"DRAM": 0.2, "ARTY": 0.2, "XBI": 0.1, "TMF": 0.0},
        }
        self.assertEqual(check_book(good, "2026-11-29"), [])
        self.assertTrue(check_book(good, "2026-11-30"))
        big = {
            "meta": {"asof": "2026-11-29"},
            "weights": {"DRAM": 0.3, "ARTY": 0.0, "XBI": 0.0, "TMF": -0.1},
        }
        # 종목 상한 25% + 숏 금지 둘 다 잡는다.
        problems = check_book(big, "2026-11-29")
        self.assertEqual(len(problems), 2)
        self.assertTrue(any("음수" in p for p in problems))
        self.assertTrue(any("종목 한도" in p for p in problems))

    def test_path_stats_and_risk_grade(self):
        stats = path_stats([0.10, -0.50, 0.20], ["2020-01", "2020-02", "2020-03"])
        self.assertLess(stats["maxdd"], -0.45)
        self.assertEqual(stats["worst_month"], "2020-02")
        self.assertEqual(risk_grade(0.30)["grade"], "1등급")
        self.assertEqual(risk_grade(0.10)["grade"], "3등급")
        self.assertEqual(risk_grade(0.02)["grade"], "5등급")

    def test_factsheet_path_compounds_monthly_returns(self):
        flat = {code: 0.0 for code in SLEEVE_ORDER}
        wf = {
            "start": "2020-01",
            "end": "2020-03",
            "ends": ["2020-02", "2020-03"],
            "mix": [0.10, -0.10],
            "order": [0.0, 0.0],
            "order_net": [-0.01, -0.01],
            "bench": [0.05, -0.05],
        }
        sheet = build_factsheet(
            wf,
            {"DRAM": 1.0, "ARTY": 0.0, "XBI": 0.0, "TMF": 0.0},
            flat,
            {"DRAM": 0.10, "ARTY": 0.0, "XBI": 0.0, "TMF": 0.0},
            flat,
            {"DRAM": 0.04, "ARTY": 0.0, "XBI": 0.0, "TMF": 0.0},
            0.20,
            0.0,
        )
        self.assertEqual(sheet["path"]["months"], ["2020-01", "2020-02", "2020-03"])
        self.assertAlmostEqual(sheet["path"]["mix"][1], 1.1, places=4)
        self.assertAlmostEqual(sheet["path"]["mix"][2], 0.99, places=4)
        self.assertEqual(sheet["path"]["order"], [1.0, 1.0, 1.0])
        self.assertAlmostEqual(sheet["books"]["mix"]["net_raw"], 0.06)

    def test_order_cap_stays_small_until_live(self):
        self.assertEqual(order_cap(10000, False, ""), 500)
        self.assertEqual(order_cap(10000, True, ""), 3000)
        self.assertEqual(order_cap(10000, True, "800"), 800)

    def test_env_parser_ignores_comments_and_other_keys(self):
        import tempfile

        handle = tempfile.NamedTemporaryFile("w", delete=False, encoding="utf-8")
        handle.write('# BINANCE_API_KEY="old"\nOTHER=1\nBINANCE_API_KEY="abc"\n')
        handle.write("BINANCE_API_SECRET='xyz'\n")
        handle.close()
        try:
            found = parse_env_file(handle.name)
        finally:
            os.remove(handle.name)
        self.assertEqual(found["BINANCE_API_KEY"], "abc")
        self.assertEqual(found["BINANCE_API_SECRET"], "xyz")
        self.assertNotIn("OTHER", found)

    def test_tmf_budget_is_graduated_by_correlation(self):
        from pipeline.risk import hedge_scale

        self.assertEqual(hedge_scale(None), 0.0)
        self.assertEqual(hedge_scale(-0.5), 1.0)
        self.assertEqual(hedge_scale(0.3), 0.0)
        self.assertAlmostEqual(hedge_scale(-0.05), 0.5, places=6)
        self.assertTrue(0.0 < hedge_scale(0.0) < 1.0)

    def test_public_live_book_keeps_amounts_without_order_ids(self):
        from engine.live_report import public_view

        report = {
            "asof": "2026-11-30 08:05",
            "start": "2026-11-29 19:38",
            "base": 130.0,
            "leverage": 2,
            "account": {
                "wallet_usdt": 41.6,
                "margin_balance": 41.8,
                "available": 23.9,
                "initial_margin": 17.9,
            },
            "pnl": {
                "realized": 0.0,
                "unrealized": 0.21,
                "funding": -0.003,
                "fee": 0.014,
                "net": 0.19,
                "value": 130.19,
                "ret_base": 0.0015,
                "gross": 35.9,
                "gross_pct": 0.276,
                "turnover": 35.7,
                "n_fills": 4,
            },
            "positions": [
                {
                    "code": "DRAM",
                    "qty": 0.16,
                    "entry": 37.7,
                    "mark": 38.5,
                    "notional": 6.16,
                    "weight": 0.047,
                    "upnl": 0.13,
                    "upnl_pct": 0.02,
                    "liq": None,
                }
            ],
            "fills": [
                {
                    "time": "t",
                    "code": "DRAM",
                    "side": "BUY",
                    "qty": 0.16,
                    "price": 37.7,
                    "quote": 6.03,
                    "fee": 0.0024,
                    "realized": 0.0,
                    "maker": False,
                    "orderId": 999,
                }
            ],
            "metrics": {},
            "history": [{"t": "t", "value": 130.19, "net": 0.19}],
        }
        view = public_view(report)
        self.assertEqual(view["base"], 130.0)
        self.assertEqual(view["account"]["wallet_usdt"], 41.6)
        self.assertEqual(view["pnl"]["gross_usdt"], 35.9)
        self.assertEqual(view["pnl"]["net_usdt"], 0.19)
        self.assertEqual(view["positions"][0]["qty"], 0.16)
        self.assertEqual(view["positions"][0]["notional"], 6.16)
        self.assertEqual(view["fills"][0]["quote"], 6.03)
        self.assertNotIn("orderId", view["fills"][0])
        self.assertAlmostEqual(
            view["account"]["exposure_wallet"], 35.9 / 41.8, places=6
        )
        self.assertAlmostEqual(view["history"][0]["ret"], 0.19 / 130.0, places=9)
        self.assertEqual(view["history"][0]["value_usdt"], 130.19)

    def test_track_scores_matured_forecasts(self):
        from pipeline.track import evaluate

        days = ["2026-01-%02d" % d for d in range(1, 32)] + [
            "2026-02-%02d" % d for d in range(1, 29)
        ]
        prices = {
            code: {day: 100.0 * (1.0 + 0.002 * i) for i, day in enumerate(days)}
            for code in SLEEVE_ORDER
        }
        rows = [
            {
                "date": "2026-01-01",
                "base_date": "2026-01-01",
                "code": code,
                "price": 100.0,
                "mu": 0.1 if code != "TMF" else -0.1,
                "exp6": 0.05,
                "exp12": 0.1,
                "vol": 0.3,
                "p10_6": None,
                "p90_6": None,
                "p10_12": None,
                "p90_12": None,
                "score": 0.5,
            }
            for code in SLEEVE_ORDER
        ]
        out = evaluate(rows, prices)
        week = out["by_code"]["DRAM"]["5"]
        self.assertEqual(week["n"], 1)
        self.assertEqual(week["hit"], 1.0)
        self.assertEqual(out["by_code"]["TMF"]["5"]["hit"], 0.0)
        self.assertEqual(out["by_code"]["DRAM"]["63"]["n"], 0)
        self.assertGreater(out["n_pending"], 0)

    def test_review_multiplier_is_half_applied_and_bounded(self):
        base = {code: _sleeve(0.05, 0.05, ic=0.1) for code in SLEEVE_ORDER}
        sleeves = _with_history(base, -0.6)
        plain = build_book(sleeves, _marks(), "2026-11-29", "t")
        review = {
            "date": "2026-11-29",
            "sleeves": {
                code: {"multiplier": 1.0, "stance": "동의"} for code in SLEEVE_ORDER
            },
        }
        review["sleeves"]["ARTY"] = {"multiplier": 1.3, "stance": "동의", "why": "test"}
        tilted = build_book(sleeves, _marks(), "2026-11-29", "t", review=review)
        card = {c["code"]: c for c in tilted["sleeves"]}["ARTY"]
        self.assertAlmostEqual(card["review_eff"], 1.15, places=6)
        ref = {c["code"]: c for c in plain["sleeves"]}["ARTY"]
        self.assertAlmostEqual(
            card["multiplier"], min(1.6, ref["multiplier"] * 1.15), places=6
        )
        self.assertTrue(tilted["review"]["present"])
        self.assertFalse(plain["review"]["present"])

    def test_review_check_clamps_and_rejects(self):
        import json as _json
        import tempfile
        from pipeline import review as rv

        old = rv.REVIEW_DIR
        with tempfile.TemporaryDirectory() as tmp:
            rv.REVIEW_DIR = tmp
            try:
                good = {
                    "date": "2026-11-29",
                    "sleeves": {
                        c: {"multiplier": 2.0, "stance": "x"} for c in SLEEVE_ORDER
                    },
                }
                with open(
                    os.path.join(tmp, "2026-11-29.json"), "w", encoding="utf-8"
                ) as h:
                    _json.dump(good, h)
                self.assertTrue(rv.check("2026-11-29"))
                saved = rv.load_review("2026-11-29")
                self.assertEqual(saved["sleeves"]["DRAM"]["multiplier"], 1.3)
                self.assertEqual(saved["sleeves"]["DRAM"]["stance"], "부분 동의")
                bad = {"date": "2026-11-30", "sleeves": {"DRAM": {"multiplier": 1.0}}}
                with open(
                    os.path.join(tmp, "2026-11-30.json"), "w", encoding="utf-8"
                ) as h:
                    _json.dump(bad, h)
                self.assertFalse(rv.check("2026-11-30"))
                self.assertIsNone(rv.load_review("2026-11-30"))
            finally:
                rv.REVIEW_DIR = old

    def test_prior_is_haircut_long_run_return(self):
        from pipeline.book import _prior

        def sleeve(annual, years):
            rows, level = [], 100.0
            for i in range(years * 12 + 1):
                rows.append(
                    {"d": "%04d-%02d-01" % (2000 + i // 12, i % 12 + 1), "v": level}
                )
                level *= (1.0 + annual) ** (1.0 / 12.0)
            return {"history_basket": rows}

        self.assertAlmostEqual(_prior(sleeve(0.20, 20))["prior"], 0.10, places=3)
        self.assertAlmostEqual(_prior(sleeve(0.40, 20))["prior"], 0.15, places=6)  # 상한
        self.assertEqual(_prior(sleeve(-0.05, 20))["prior"], 0.0)  # 하한
        self.assertEqual(_prior(sleeve(0.20, 5))["prior"], 0.0)  # 이력 부족

    def test_market_hedge_shorts_spy_only_in_downtrend(self):
        from pipeline import market_hedge

        weights = {
            "DRAM": 0.1,
            "ARTY": 0.2,
            "XBI": 0.2,
            "XLE": 0.2,
            "XAU": 0.2,
            "TMF": 0.1,
        }
        up = {"levels": {"2026-01": 100.0, "2026-11": 107.0}}
        down = {"levels": {"2026-01": 100.0, "2026-11": 95.0}}
        off = market_hedge.decide(up, weights, "2026-12-05")
        self.assertFalse(off["on"])
        self.assertEqual(off["weight"], 0.0)
        on = market_hedge.decide(down, weights, "2026-12-20")
        self.assertTrue(on["on"])
        self.assertAlmostEqual(on["weight"], -0.7)  # 주식 4종 합만큼, 금·TMF 제외
        # 자료가 없으면 끈다(진행 중인 12월은 쓰지 않음).
        self.assertFalse(
            market_hedge.decide({"levels": {"2026-12": 50.0}}, weights, "2026-12-05")[
                "on"
            ]
        )

    def test_market_hedge_short_passes_checks_and_orders_sell(self):
        # 주식 합 60%(상한 25% 안) → SPY −60% 허용. XAU는 주식 슬리브가 아님.
        weights = {c: 0.0 for c in SLEEVE_ORDER}
        weights.update(
            {"DRAM": 0.25, "ARTY": 0.25, "XBI": 0.10, "XAU": 0.20, "SPY": -0.60}
        )
        book = {"meta": {"asof": "2026-12-05"}, "weights": weights, "sleeves": []}
        self.assertEqual(check_book(book, "2026-12-05"), [])
        weights["SPY"] = -0.7
        self.assertTrue(any("시장 헤지" in p for p in check_book(book, "2026-12-05")))
        weights["SPY"] = 0.1
        self.assertTrue(any("양수" in p for p in check_book(book, "2026-12-05")))
        weights["DRAM"] = -0.1
        self.assertTrue(any("DRAM" in p for p in check_book(book, "2026-12-05")))
        weights.update({"DRAM": 0.25, "SPY": -0.60})
        specs = {
            SYMBOLS[c]: {
                "step": 0.001,
                "min_qty": 0.001,
                "tick": 0.01,
                "min_notional": 5.0,
            }
            for c in SLEEVE_ORDER + ["SPY"]
        }
        market = {
            s: {"mark": 100.0, "bid": 99.99, "ask": 100.01, "quote_volume": 1e7}
            for s in specs
        }
        orders = {
            o["symbol"]: o for o in target_orders(book, 1000, {}, 1000, specs, market)
        }
        spy = orders["SPYUSDT"]
        self.assertEqual(spy["side"], "SELL")
        self.assertFalse(spy["reduceOnly"])
        self.assertAlmostEqual(spy["quantity"], 6.0)
        # 헤지를 끄면 숏을 사서 닫는다(reduce-only).
        weights["SPY"] = 0.0
        close = {
            o["symbol"]: o
            for o in target_orders(book, 1000, {"SPYUSDT": -6.0}, 1000, specs, market)
        }
        self.assertEqual(close["SPYUSDT"]["side"], "BUY")
        self.assertTrue(close["SPYUSDT"]["reduceOnly"])
        # 숏이 켜지면 증거금 상한을 롱+숏 총노출로 나눈다.
        self.assertAlmostEqual(sizing_base(1000.0, "1000", 1, 1.6), 1000.0 * 0.95 / 1.6)

    def test_walk_forward_market_hedge_only_after_negative_run(self):
        months = ["2000-%02d" % m for m in range(1, 13)] + [
            "2001-%02d" % m for m in range(1, 13)
        ]
        n = len(months)
        simple = {c: [0.01] * n for c in SLEEVE_ORDER}
        returns = {
            "ends": months,
            "simple": simple,
            "start": "1999-12",
            "end": months[-1],
        }
        spy = [-0.01] * n
        plain = walk_forward(returns, look=12)
        hedged = walk_forward(returns, look=12, hedge=spy)
        self.assertEqual(plain["market_hedge_share"], 0.0)
        self.assertEqual(hedged["market_hedge_share"], 1.0)
        # SPY 가 계속 빠지니 숏이 수익을 더한다.
        self.assertGreater(sum(hedged["order"]), sum(plain["order"]))

    def test_trend_exit_reads_last_complete_month_only(self):
        from pipeline.trend import sleeve_trail

        sleeve = {
            "history_basket": [
                {"d": "2026-01-30", "v": 100.0},
                {"d": "2026-11-28", "v": 95.0},
                {"d": "2026-12-05", "v": 130.0},  # 진행 중인 12월은 쓰지 않는다
            ]
        }
        info = sleeve_trail(sleeve, "2026-12-06")
        self.assertEqual(info["month"], "2026-11")
        self.assertAlmostEqual(info["trail"], -0.05)
        self.assertTrue(info["exit"])
        sleeve["history_basket"][1]["v"] = 101.0
        self.assertFalse(sleeve_trail(sleeve, "2026-12-06")["exit"])
        # 자료가 없으면 비우지 않는다.
        self.assertFalse(sleeve_trail({"history_basket": []}, "2026-12-06")["exit"])

    def test_trend_exit_zeroes_sleeve_keeps_cash_and_shrinks_spy_hedge(self):
        sleeves = _with_history(
            {code: _sleeve(0.05, 0.05, ic=0.1) for code in SLEEVE_ORDER}
        )
        before = build_book(sleeves, _marks(), "2026-11-29", "t")

        def fake(sleeve, asof, months=10, **kw):
            down = sleeve is sleeves["DRAM"]
            return {
                "trail": -0.1 if down else 0.1,
                "month": "2026-10",
                "lookback": months,
                "exit": down,
            }

        down_market = {"levels": {"2026-10": 100.0, "2025-12": 110.0}}
        with mock.patch("pipeline.book.sleeve_trail", fake):
            book = build_book(sleeves, _marks(), "2026-11-29", "t", market=down_market)
        self.assertAlmostEqual(
            book["weights"]["DRAM"], min(before["weights"]["DRAM"], TREND_EXIT_FLOOR)
        )
        # 비운 비중은 다른 슬리브로 옮기지 않는다(현금).
        for code in SLEEVE_ORDER:
            if code != "DRAM":
                self.assertAlmostEqual(book["weights"][code], before["weights"][code])
        card = next(c for c in book["sleeves"] if c["code"] == "DRAM")
        self.assertIn("하락 추세", card["blocked"])
        self.assertIn("하한", card["blocked"])
        with mock.patch("pipeline.book.sleeve_trail", fake), mock.patch(
            "pipeline.book.TREND_EXIT_FLOOR", 0.0
        ):
            zero = build_book(sleeves, _marks(), "2026-11-29", "t", market=down_market)
        self.assertEqual(zero["weights"]["DRAM"], 0.0)
        # SPY 헤지는 남은 주식 비중 합만큼만.
        rest = sum(book["weights"][c] for c in EQUITY_SLEEVES)
        self.assertAlmostEqual(book["weights"]["SPY"], -rest)
        self.assertEqual(check_book(book, "2026-11-29"), [])

    def test_walk_forward_trend_exit_lowers_gross(self):
        returns = monthly_returns(
            _with_history({code: _sleeve(0.05, 0.05, ic=0.1) for code in SLEEVE_ORDER})
        )
        on = walk_forward(returns)
        off = walk_forward(returns, trend_months=0)
        floor0 = walk_forward(returns, exit_floor=0.0)
        self.assertLessEqual(floor0["gross_avg"], on["gross_avg"])
        self.assertEqual(off["trend_exit_avg"], 0.0)
        self.assertGreater(on["trend_exit_avg"], 0.0)
        self.assertLess(on["gross_avg"], off["gross_avg"])

    def test_trend_reentry_after_deep_drop_and_fast_rebound(self):
        from pipeline.trend import exits_at, sleeve_trail

        # 10개월 −30% 뒤 최근 3개월 반등: 주식 슬리브만 재진입, depth=0(꺼짐)이면 그대로 이탈
        path = [-0.06] * 7 + [0.03, 0.03, 0.03]
        levels, v = [], 100.0
        for r in path:
            v *= 1 + r
            levels.append(v)
        hist = [{"d": "2025-12-28", "v": 100.0}] + [
            {"d": "2026-%02d-28" % (k + 1), "v": lv} for k, lv in enumerate(levels)
        ]
        sleeve = {"history_basket": hist}
        off = sleeve_trail(sleeve, "2026-11-15", code="DRAM", depth=0.0)
        self.assertTrue(off["exit"])
        self.assertFalse(off["reentry"])
        on = sleeve_trail(sleeve, "2026-11-15", code="DRAM", depth=0.2)
        self.assertFalse(on["exit"])
        self.assertTrue(on["reentry"])
        self.assertGreater(on["fast"], 0)
        self.assertTrue(
            sleeve_trail(sleeve, "2026-11-15", code="XAU", depth=0.2)["exit"]
        )
        self.assertTrue(
            sleeve_trail(sleeve, "2026-11-15", code="DRAM", depth=0.5)["exit"]
        )

        simple = {code: [0.01] * 10 for code in SLEEVE_ORDER}
        simple["DRAM"] = list(path)
        simple["XAU"] = list(path)
        self.assertEqual(exits_at(simple, 10, depth=0.0), ["DRAM", "XAU"])
        self.assertEqual(exits_at(simple, 10, depth=0.2), ["XAU"])

    def test_review_history_scores_past_calls_against_mean(self):
        import tempfile
        from pipeline import track

        with tempfile.TemporaryDirectory() as tmp:
            mults = {code: 1.0 for code in SLEEVE_ORDER}
            mults["DRAM"], mults["ARTY"] = 1.2, 0.8
            review = {
                "date": "2026-12-01",
                "headline": "h",
                "sleeves": {
                    c: {"multiplier": m, "stance": "동의", "why": "w"}
                    for c, m in mults.items()
                },
            }
            with open(
                os.path.join(tmp, "2026-12-01.json"), "w", encoding="utf-8"
            ) as handle:
                json.dump(review, handle)
            prices = {
                c: {"2026-11-30": 100.0, "2026-12-04": 100.0} for c in SLEEVE_ORDER
            }
            prices["DRAM"]["2026-12-04"] = 110.0  # 평균보다 오름 → 1.2 맞음
            prices["ARTY"]["2026-12-04"] = 105.0  # 평균보다 오름 → 0.8 틀림
            with mock.patch.object(track, "REVIEW_DIR", tmp):
                out = track.review_history("2026-12-05", prices)
                self.assertEqual(track.review_history("2026-12-01", prices), [])
        self.assertEqual(len(out), 1)
        rows = out[0]["sleeves"]
        self.assertEqual(rows["DRAM"]["call"], "맞음")
        self.assertEqual(rows["ARTY"]["call"], "틀림")
        self.assertNotIn("call", rows["XBI"])
        self.assertAlmostEqual(rows["DRAM"]["rel"], 0.10 - 0.15 / len(SLEEVE_ORDER), places=4)
        self.assertEqual(out[0]["calls"], 2)
        self.assertAlmostEqual(out[0]["hit"], 0.5)

    def test_rate_gate_blocks_tmf_budget(self):
        from pipeline.rates import blocks_at, rate_gate

        data = {
            "levels": {"2025-10": 4.0, "2026-10": 4.3, "2026-11": 4.1, "2025-11": 4.0}
        }
        on = rate_gate(data, "2026-11-20")  # 2026-10 말: 12개월 +0.30%p
        self.assertTrue(on["block"])
        self.assertAlmostEqual(on["change"], 0.3)
        self.assertFalse(rate_gate(data, "2026-12-03")["block"])  # 2026-11 말: +0.10%p
        self.assertFalse(rate_gate({}, "2026-12-03")["block"])
        self.assertFalse(rate_gate(data, "2026-11-20", months=0)["block"])
        self.assertEqual(
            blocks_at(data, ["2026-10", "2026-11", "2026-12"]), [False, True, False]
        )

        returns = monthly_returns(
            _with_history({code: _sleeve(0.05, 0.05, ic=0.1) for code in SLEEVE_ORDER})
        )
        stats = window_stats(
            returns["simple"], len(returns["ends"]), 36, returns.get("avail")
        )
        free = base_allocation(stats["vol"], stats["corr"], -0.5)
        shut = base_allocation(stats["vol"], stats["corr"], -0.5, rate_block=True)
        self.assertGreater(free["weights"]["TMF"], 0.0)
        self.assertEqual(shut["weights"].get("TMF", 0.0), 0.0)
        self.assertFalse(shut["hedge_on"])
        self.assertTrue(shut["rate_block"])

        sleeves = _with_history(
            {code: _sleeve(0.05, 0.05, ic=0.1) for code in SLEEVE_ORDER}
        )
        rising = {"levels": {"2025-10": 3.0, "2026-10": 4.0}}
        book = build_book(sleeves, _marks(), "2026-11-29", "t", rates=rising)
        self.assertEqual(book["weights"]["TMF"], 0.0)
        card = next(c for c in book["sleeves"] if c["code"] == "TMF")
        self.assertIn("10년물", card["blocked"])
        self.assertEqual(check_book(book, "2026-11-29"), [])


if __name__ == "__main__":
    unittest.main()
