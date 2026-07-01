import unittest

from limit_lock.theme_selection import ThemeSelectionAnalyzer, ThemeSelectionInput


class ThemeSelectionAnalyzerTest(unittest.TestCase):
    def test_selects_strongest_theme_for_next_module(self):
        limit_up_rows = [
            limit_up("600001", "样本A", "半导体", 2, "093000", 300000000, 0, 3000000000, 10000000000),
            limit_up("600002", "样本B", "半导体", 1, "094000", 250000000, 0, 2500000000, 9000000000),
            limit_up("000001", "样本C", "半导体", 1, "095000", 220000000, 0, 2200000000, 8000000000),
            limit_up("002001", "样本D", "半导体", 1, "101000", 180000000, 0, 1800000000, 7000000000),
            limit_up("603001", "样本E", "半导体", 1, "102000", 150000000, 0, 1500000000, 6000000000),
            limit_up("605001", "样本F", "家居用品", 1, "110000", 20000000, 0, 300000000, 5000000000),
        ]
        previous_rows = [
            feedback("600001", "样本A", "半导体", True, 6.0),
            feedback("600002", "样本B", "半导体", True, 4.0),
            feedback("000001", "样本C", "半导体", False, 2.0),
        ]
        result = ThemeSelectionAnalyzer().analyze(
            ThemeSelectionInput(
                trade_date="2026-07-01",
                market_context={
                    "allow_trade": True,
                    "market_regime": "修复",
                    "market_score": 75,
                    "attack_level": "标准出手",
                    "max_position_pct": 0.15,
                    "risk_flags": [],
                },
                limit_up_rows=limit_up_rows,
                previous_feedback_rows=previous_rows,
            )
        )

        self.assertEqual(result.status, "pass")
        self.assertEqual(result.selected_themes[0]["theme_name"], "半导体")
        self.assertIn("半导体", result.next_context["allowed_themes"])
        self.assertIn("intraday_candidates", result.next_context["preferred_next_modules"])

    def test_market_cycle_block_only_allows_watch(self):
        result = ThemeSelectionAnalyzer().analyze(
            ThemeSelectionInput(
                trade_date="2026-07-01",
                market_context={
                    "allow_trade": False,
                    "market_regime": "退潮",
                    "attack_level": "防守",
                },
                limit_up_rows=[
                    limit_up("600001", "样本A", "半导体", 3, "093000", 500000000, 0, 8000000000, 10000000000),
                    limit_up("600002", "样本B", "半导体", 2, "094000", 500000000, 0, 8000000000, 10000000000),
                    limit_up("600003", "样本C", "半导体", 1, "095000", 500000000, 0, 8000000000, 10000000000),
                    limit_up("600004", "样本D", "半导体", 1, "095500", 500000000, 0, 8000000000, 10000000000),
                    limit_up("600005", "样本E", "半导体", 1, "100000", 500000000, 0, 8000000000, 10000000000),
                ],
            )
        )

        self.assertEqual(result.status, "watch")
        self.assertFalse(result.selected_themes)
        self.assertIn("半导体", result.next_context["watch_themes"])


def limit_up(
    code,
    name,
    industry,
    consecutive_boards,
    first_limit_time,
    seal_amount_yuan,
    failed_open_count,
    amount_yuan,
    float_market_cap_yuan,
):
    return {
        "code": code,
        "name": name,
        "industry": industry,
        "consecutive_boards": consecutive_boards,
        "first_limit_time": first_limit_time,
        "last_limit_time": first_limit_time,
        "seal_amount_yuan": seal_amount_yuan,
        "failed_open_count": failed_open_count,
        "amount_yuan": amount_yuan,
        "float_market_cap_yuan": float_market_cap_yuan,
    }


def feedback(code, name, industry, promoted, change_pct):
    return {
        "code": code,
        "name": name,
        "previous_industry": industry,
        "current_change_pct": change_pct,
        "is_promoted": promoted,
        "is_high_board_negative": False,
    }


if __name__ == "__main__":
    unittest.main()
