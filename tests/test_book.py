"""배분 규칙이 점예측을 그대로 사지 않는지 확인한다."""
from __future__ import annotations

import math
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from engine.credentials import parse_env_file  # noqa: E402
from engine.rebalance import floor_step, limit_price, order_cap  # noqa: E402
from pipeline.book import (  # noqa: E402
    SLEEVE_ORDER,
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
    tilt_multiplier,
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


def _marks():
    return {code: {"mark": 100.0, "funding_ann": 0.0} for code in SLEEVE_ORDER}


class BookTests(unittest.TestCase):
    def test_negative_ic_is_flat_even_if_forecast_is_large(self):
        sleeves = {code: _sleeve(0.20, 0.25, ic=-0.05) for code in SLEEVE_ORDER}
        book = build_book(sleeves, _marks(), "2026-11-29", "2026-11-29T18:00")
        self.assertEqual(book["meta"]["stance"], "운용")
        self.assertGreater(book["meta"]["gross"], 0.05)
        self.assertLessEqual(book["meta"]["port_vol"], 0.10 + 1e-9)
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
        sleeves = {
            code: _sleeve(0.03, 0.04, ic=0.05, n_eval=40) for code in SLEEVE_ORDER
        }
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
        self.assertLessEqual(book["weights"]["ARTY"], 0.25)
        self.assertGreater(book["weights"]["DRAM"], 0.0)
        self.assertEqual(book["meta"]["stance"], "운용")
        self.assertLessEqual(book["meta"]["port_vol"], 0.10 + 1e-9)
        self.assertLessEqual(book["meta"]["gross"], 0.60 + 1e-9)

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
                {"DRAM": bad, "ARTY": good, "XBI": good, "TMF": good},
                _marks(),
                "2026-11-29",
                "t",
            )["sleeves"][0]["skill"],
            build_book(
                {"DRAM": good, "ARTY": good, "XBI": good, "TMF": good},
                _marks(),
                "2026-11-29",
                "t",
            )["sleeves"][0]["skill"],
        )

    def test_vol_target_scales_a_hot_book(self):
        weights = {code: 0.25 for code in SLEEVE_ORDER}
        vols = {code: 0.50 for code in SLEEVE_ORDER}
        scaled = scale_weights(weights, vols)
        self.assertLessEqual(sum(abs(v) for v in scaled.values()), 0.60 + 1e-9)
        self.assertLessEqual(port_vol(scaled, vols), 0.10 + 1e-6)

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
        self.assertAlmostEqual(weights["DRAM"], 0.40, places=2)
        self.assertAlmostEqual(sum(weights.values()), 1.0, places=6)

    def test_bad_hedge_history_cuts_the_multiplier(self):
        cut = tilt_multiplier(-0.04, 0.02, -0.15, 0.18)
        kept = tilt_multiplier(-0.04, 0.02, -0.15, -0.30)
        self.assertTrue(cut["hedge_cut"])
        self.assertFalse(kept["hedge_cut"])
        self.assertLess(cut["multiplier"], kept["multiplier"])
        self.assertGreater(cut["multiplier"], 0)

    def test_path_stats_and_risk_grade(self):
        stats = path_stats([0.10, -0.50, 0.20], ["2020-01", "2020-02", "2020-03"])
        self.assertLess(stats["maxdd"], -0.45)
        self.assertEqual(stats["worst_month"], "2020-02")
        self.assertEqual(risk_grade(0.30)["grade"], "1등급")
        self.assertEqual(risk_grade(0.10)["grade"], "3등급")
        self.assertEqual(risk_grade(0.02)["grade"], "5등급")

    def test_factsheet_path_compounds_monthly_returns(self):
        simple = {code: [0.10, -0.10] for code in SLEEVE_ORDER}
        simple["TMF"] = [0.0, 0.0]
        flat = {code: 0.0 for code in SLEEVE_ORDER}
        sheet = build_factsheet(
            {
                "start": "2020-01",
                "end": "2020-03",
                "n_months": 2,
                "ends": ["2020-02", "2020-03"],
                "simple": simple,
            },
            {"DRAM": 1.0, "ARTY": 0.0, "XBI": 0.0, "TMF": 0.0},
            flat,
            flat,
            flat,
            0.20,
            0.0,
        )
        self.assertEqual(sheet["path"]["months"], ["2020-01", "2020-02", "2020-03"])
        self.assertAlmostEqual(sheet["path"]["mix"][1], 1.1, places=4)
        self.assertAlmostEqual(sheet["path"]["mix"][2], 0.99, places=4)
        self.assertEqual(sheet["path"]["order"], [1.0, 1.0, 1.0])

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


if __name__ == "__main__":
    unittest.main()
