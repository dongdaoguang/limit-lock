import unittest

from limit_lock.market_cycle import MarketBreadthInput, MarketCycleAnalyzer


class MarketCycleAnalyzerTest(unittest.TestCase):
    def test_main_rise_allows_trading(self):
        result = MarketCycleAnalyzer().analyze(
            MarketBreadthInput(
                trade_date="2026-06-30",
                limit_up_count=92,
                limit_down_count=1,
                failed_limit_up_count=12,
                highest_consecutive_boards=7,
                avg_next_day_premium_pct=4.5,
                advancers=3600,
                decliners=1100,
                market_turnover_yi=11000,
                previous_market_turnover_yi=9300,
                index_change_pct=1.2,
            )
        )

        self.assertEqual(result.regime, "主升")
        self.assertTrue(result.allow_trade)
        self.assertEqual(result.status, "pass")
        self.assertIn("intraday_candidates", result.next_context["preferred_next_modules"])

    def test_recession_blocks_trading(self):
        result = MarketCycleAnalyzer().analyze(
            MarketBreadthInput(
                trade_date="2026-06-30",
                limit_up_count=18,
                limit_down_count=24,
                failed_limit_up_count=28,
                highest_consecutive_boards=2,
                avg_next_day_premium_pct=-3.2,
                advancers=900,
                decliners=3900,
                market_turnover_yi=6800,
                previous_market_turnover_yi=8300,
                index_change_pct=-1.8,
                high_board_negative_count=4,
            )
        )

        self.assertIn(result.regime, {"退潮", "冰点"})
        self.assertFalse(result.allow_trade)
        self.assertEqual(result.status, "block")
        self.assertIn("炸板率偏高", result.risk_flags)


if __name__ == "__main__":
    unittest.main()
