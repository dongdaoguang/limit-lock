import unittest

from limit_lock.stock_kline_analysis import StockKlineAnalysisAnalyzer, StockKlineAnalysisInput


class StockKlineAnalysisAnalyzerTest(unittest.TestCase):
    def test_scores_breakout_or_launch_candidate_highly(self):
        rows = build_breakout_rows("600001", "样本A", "2026-07-01")
        result = StockKlineAnalysisAnalyzer().analyze_one(
            StockKlineAnalysisInput(
                trade_date="2026-07-01",
                code="600001",
                name="样本A",
                kline_rows=rows,
                current_limit_row={"first_limit_time": "093500", "failed_open_count": 0},
            )
        )

        self.assertIn(result.cycle_phase, {"base_breakout", "launch_confirm", "main_rising"})
        self.assertGreaterEqual(result.kline_score, 70)
        self.assertIn("cycle_phase", result.component_scores)
        self.assertEqual(result.kline_model_version, "v2")
        self.assertIn("close_limit_probability_pct", result.probability_estimates)
        self.assertIn("volatility_compression", result.factor_states)

    def test_penalizes_high_volume_exhaustion(self):
        rows = build_exhaustion_rows("600002", "样本B", "2026-07-01")
        result = StockKlineAnalysisAnalyzer().analyze_one(
            StockKlineAnalysisInput(
                trade_date="2026-07-01",
                code="600002",
                name="样本B",
                kline_rows=rows,
                current_limit_row={"first_limit_time": "142500", "failed_open_count": 4},
                historical_limit_rows=[{"code": "600002", "failed_open_count": 1}] * 4,
            )
        )

        self.assertEqual(result.cycle_phase, "exhaustion")
        self.assertIn("高位衰竭", result.risk_flags)
        self.assertLess(result.kline_score, 55)
        self.assertEqual(result.probability_caps["close_limit_probability_cap_pct"], 18.0)
        self.assertLessEqual(result.probability_estimates["close_limit_probability_pct"], 18.0)

    def test_detects_v2_compression_breakout_metrics(self):
        rows = build_compression_breakout_rows("600003", "样本C", "2026-07-01")
        result = StockKlineAnalysisAnalyzer().analyze_one(
            StockKlineAnalysisInput(
                trade_date="2026-07-01",
                code="600003",
                name="样本C",
                kline_rows=rows,
                current_limit_row={"first_limit_time": "094000", "failed_open_count": 0},
            )
        )

        self.assertIn(result.factor_states["volatility_compression"], {"compression_breakout", "normal_breakout"})
        self.assertTrue(result.metrics["breakout_after_compression"])
        self.assertIn("chip_pressure", result.component_scores)
        self.assertGreater(result.probability_estimates["touch_limit_probability_pct"], 0)

    def test_batch_result_exposes_analysis_by_code_for_downstream(self):
        analyzer = StockKlineAnalysisAnalyzer()
        result = analyzer.analyze(
            [
                StockKlineAnalysisInput(
                    trade_date="2026-07-01",
                    code="600001",
                    name="样本A",
                    kline_rows=build_breakout_rows("600001", "样本A", "2026-07-01"),
                ),
                StockKlineAnalysisInput(
                    trade_date="2026-07-01",
                    code="600002",
                    name="样本B",
                    kline_rows=build_exhaustion_rows("600002", "样本B", "2026-07-01"),
                    current_limit_row={"failed_open_count": 4},
                ),
            ],
            trade_date="2026-07-01",
        )

        self.assertIn("600001", result.analysis_by_code)
        self.assertIn("600002", result.next_context["analysis_by_code"])
        self.assertIn("intraday_candidates", result.next_context["preferred_next_modules"])


def build_breakout_rows(code, name, trade_date):
    rows = []
    price = 10.0
    for index in range(79):
        price += 0.015
        rows.append(kline_row(code, name, f"2026-04-{index + 1:02d}" if index < 30 else f"2026-05-{index - 29:02d}", price, 100000000))
    current_close = round(rows[-1]["close"] * 1.1, 2)
    rows.append(
        {
            "trade_date": trade_date,
            "code": code,
            "name": name,
            "open": round(rows[-1]["close"] * 1.02, 2),
            "high": current_close,
            "low": round(rows[-1]["close"] * 1.01, 2),
            "close": current_close,
            "volume": 3000000,
            "amount": 260000000,
            "turnover_pct": 6.0,
            "is_limit_up": True,
        }
    )
    return rows


def build_exhaustion_rows(code, name, trade_date):
    rows = []
    price = 10.0
    for index in range(79):
        price *= 1.02
        rows.append(kline_row(code, name, f"2026-04-{index + 1:02d}" if index < 30 else f"2026-05-{index - 29:02d}", price, 100000000))
    current_close = round(rows[-1]["close"] * 1.1, 2)
    rows.append(
        {
            "trade_date": trade_date,
            "code": code,
            "name": name,
            "open": round(rows[-1]["close"] * 1.03, 2),
            "high": round(current_close * 1.04, 2),
            "low": round(rows[-1]["close"] * 0.99, 2),
            "close": current_close,
            "volume": 12000000,
            "amount": 800000000,
            "turnover_pct": 28.0,
            "is_limit_up": True,
        }
    )
    return rows


def build_compression_breakout_rows(code, name, trade_date):
    rows = []
    base = 10.0
    for index in range(100):
        drift = (index % 5 - 2) * 0.015
        close = base + drift + index * 0.002
        rows.append(
            {
                "trade_date": f"2026-03-{index + 1:02d}",
                "code": code,
                "name": name,
                "open": round(close * 0.998, 2),
                "high": round(close * 1.01, 2),
                "low": round(close * 0.99, 2),
                "close": round(close, 2),
                "volume": 800000,
                "amount": 80000000,
                "turnover_pct": 1.8,
            }
        )
    previous_close = rows[-1]["close"]
    rows.append(
        {
            "trade_date": trade_date,
            "code": code,
            "name": name,
            "open": round(previous_close * 1.03, 2),
            "high": round(previous_close * 1.1, 2),
            "low": round(previous_close * 1.025, 2),
            "close": round(previous_close * 1.1, 2),
            "volume": 2600000,
            "amount": 260000000,
            "turnover_pct": 5.2,
            "is_limit_up": True,
        }
    )
    return rows


def kline_row(code, name, trade_date, close, amount):
    return {
        "trade_date": trade_date,
        "code": code,
        "name": name,
        "open": round(close * 0.995, 2),
        "high": round(close * 1.01, 2),
        "low": round(close * 0.99, 2),
        "close": round(close, 2),
        "volume": 1000000,
        "amount": amount,
        "turnover_pct": 2.0,
    }


if __name__ == "__main__":
    unittest.main()
