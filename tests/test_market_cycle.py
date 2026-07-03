import unittest

from limit_lock.market_cycle import MarketBreadthInput, MarketCycleAnalyzer


def market_input(
    trade_date,
    limit_up_count,
    limit_down_count,
    failed_limit_up_count,
    highest_consecutive_boards,
    avg_next_day_premium_pct,
    promotion_rate_pct,
    advancers,
    decliners,
    high_board_negative_count=0,
    macro_total_count=None,
    macro_above_ma20_count=None,
    macro_median_return_pct=None,
    macro_up_count=None,
    macro_down_count=None,
):
    return MarketBreadthInput(
        trade_date=trade_date,
        limit_up_count=limit_up_count,
        limit_down_count=limit_down_count,
        failed_limit_up_count=failed_limit_up_count,
        highest_consecutive_boards=highest_consecutive_boards,
        avg_next_day_premium_pct=avg_next_day_premium_pct,
        promotion_rate_pct=promotion_rate_pct,
        advancers=advancers,
        decliners=decliners,
        high_board_negative_count=high_board_negative_count,
        market_turnover_yi=10000,
        macro_total_count=macro_total_count,
        macro_above_ma20_count=macro_above_ma20_count,
        macro_median_return_pct=macro_median_return_pct,
        macro_up_count=macro_up_count,
        macro_down_count=macro_down_count,
        metadata={"snapshot_main_board_count": advancers + decliners},
    )


class MarketCycleAnalyzerTest(unittest.TestCase):
    def test_fermentation_allows_trading(self):
        result = MarketCycleAnalyzer().analyze(
            MarketBreadthInput(
                trade_date="2026-06-30",
                limit_up_count=92,
                limit_down_count=1,
                failed_limit_up_count=12,
                highest_consecutive_boards=7,
                avg_next_day_premium_pct=4.5,
                promotion_rate_pct=48.0,
                advancers=3600,
                decliners=1100,
                market_turnover_yi=11000,
                previous_market_turnover_yi=9300,
                index_change_pct=1.2,
            )
        )

        self.assertEqual(result.regime, "发酵期")
        self.assertTrue(result.allow_trade)
        self.assertEqual(result.status, "pass")
        self.assertIn("intraday_candidates", result.next_context["preferred_next_modules"])
        self.assertGreater(result.bull_score, result.bear_score)
        self.assertIn("sentiment_total", result.signals)

    def test_short_cycle_excludes_macro_level_factors(self):
        result = MarketCycleAnalyzer().analyze(
            MarketBreadthInput(
                trade_date="2026-06-30",
                limit_up_count=92,
                limit_down_count=1,
                failed_limit_up_count=12,
                highest_consecutive_boards=7,
                avg_next_day_premium_pct=4.5,
                promotion_rate_pct=48.0,
                advancers=3600,
                decliners=1100,
                market_turnover_yi=7000,
                previous_market_turnover_yi=10000,
                index_change_pct=-2.5,
            )
        )

        self.assertNotIn("F8_advancer_rate", result.signals["factor_values"])
        self.assertNotIn("breadth_ratio", result.signals)
        self.assertNotIn("turnover_change_pct", result.signals)
        self.assertNotIn("index_change_pct", result.signals)
        self.assertNotIn("成交额明显萎缩", result.risk_flags)
        self.assertNotIn("指数大跌", result.risk_flags)

    def test_climax_blocks_new_trades_when_bull_score_overheats(self):
        history = [
            MarketBreadthInput(
                trade_date="2026-06-29",
                limit_up_count=18,
                limit_down_count=8,
                failed_limit_up_count=22,
                highest_consecutive_boards=2,
                avg_next_day_premium_pct=-1.5,
                promotion_rate_pct=10.0,
                advancers=1200,
                decliners=3000,
            )
        ]

        result = MarketCycleAnalyzer().analyze(
            MarketBreadthInput(
                trade_date="2026-06-30",
                limit_up_count=150,
                limit_down_count=1,
                failed_limit_up_count=5,
                highest_consecutive_boards=8,
                avg_next_day_premium_pct=5.5,
                promotion_rate_pct=55.0,
                advancers=3900,
                decliners=500,
            ),
            history,
        )

        self.assertEqual(result.regime, "高潮期")
        self.assertFalse(result.allow_trade)
        self.assertEqual(result.attack_level, "只卖不买")

    def test_recession_path_cannot_jump_directly_to_climax(self):
        history = [
            market_input("2026-07-01", 150, 1, 5, 8, 6.0, 60.0, 3800, 200),
            market_input("2026-07-02", 10, 35, 45, 1, -5.0, 2.0, 500, 3500, 5),
        ]

        result = MarketCycleAnalyzer().analyze(
            market_input("2026-07-03", 150, 1, 5, 8, 6.0, 60.0, 3900, 100),
            history,
        )

        self.assertEqual(result.previous_regime, "退潮期")
        self.assertEqual(result.static_regime, "高潮期")
        self.assertEqual(result.regime, "酝酿期")
        self.assertTrue(result.allow_trade)
        self.assertGreater(result.velocity_score, 0)

    def test_continuous_climax_raises_stagnation_warning(self):
        history = [
            market_input("2026-07-01", 18, 8, 22, 2, -1.5, 10.0, 1200, 3000),
            market_input("2026-07-02", 150, 1, 5, 8, 5.5, 55.0, 3900, 500),
        ]

        result = MarketCycleAnalyzer().analyze(
            market_input("2026-07-03", 150, 1, 5, 8, 6.0, 60.0, 3900, 100),
            history,
        )

        self.assertEqual(result.regime, "高潮期")
        self.assertEqual(result.climax_days_count, 2)
        self.assertIn("高潮钝化风险", result.risk_flags)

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

        self.assertEqual(result.regime, "退潮期")
        self.assertFalse(result.allow_trade)
        self.assertEqual(result.status, "block")
        self.assertIn("炸板率偏高", result.risk_flags)

    def test_macro_bear_forces_no_trading_even_when_short_cycle_is_strong(self):
        result = MarketCycleAnalyzer().analyze(
            market_input(
                "2026-07-03",
                150,
                1,
                5,
                8,
                6.0,
                60.0,
                3900,
                100,
                macro_total_count=4000,
                macro_above_ma20_count=200,
                macro_median_return_pct=-2.0,
                macro_up_count=300,
                macro_down_count=3500,
            )
        )

        self.assertEqual(result.macro_regime, "系统熊市期")
        self.assertFalse(result.allow_trade)
        self.assertEqual(result.max_position_pct, 0.0)
        self.assertIn("大周期系统熊市", result.risk_flags)

    def test_macro_hold_caps_short_cycle_position(self):
        result = MarketCycleAnalyzer().analyze(
            market_input(
                "2026-07-03",
                120,
                1,
                8,
                7,
                5.0,
                55.0,
                3500,
                500,
                macro_total_count=4000,
                macro_above_ma20_count=2000,
                macro_median_return_pct=0.0,
                macro_up_count=2200,
                macro_down_count=1800,
            )
        )

        self.assertEqual(result.macro_regime, "存量博弈市")
        self.assertLessEqual(result.max_position_pct, result.macro_position_limit)
        self.assertEqual(result.macro_position_limit, 0.4)


if __name__ == "__main__":
    unittest.main()
