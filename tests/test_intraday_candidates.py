import unittest

from limit_lock.intraday_candidates import IntradayCandidatesAnalyzer, IntradayCandidatesInput


class IntradayCandidatesAnalyzerTest(unittest.TestCase):
    def test_builds_core_candidate_from_strong_theme_and_kline(self):
        result = IntradayCandidatesAnalyzer().analyze(
            IntradayCandidatesInput(
                trade_date="2026-06-30",
                market_context=market_context(),
                theme_context=theme_context(),
                limit_up_rows=[
                    limit_row("600001", "样本A", "机器人", "093200", 0, 2_000_000_000, 10_000_000_000, 200_000_000, 6.0),
                ],
                kline_analysis_by_code={
                    "600001": kline_result("600001", 82, "launch_confirm", []),
                },
            )
        )

        self.assertEqual(result.status, "pass")
        self.assertEqual(len(result.core_candidates), 1)
        candidate = result.core_candidates[0]
        self.assertEqual(candidate["code"], "600001")
        self.assertEqual(candidate["candidate_status"], "core")
        self.assertGreater(candidate["close_limit_probability"], 0)
        self.assertIn("600001", result.next_context["candidate_by_code"])

    def test_kline_exhaustion_downgrades_to_watch(self):
        result = IntradayCandidatesAnalyzer().analyze(
            IntradayCandidatesInput(
                trade_date="2026-06-30",
                market_context=market_context(),
                theme_context=theme_context(),
                limit_up_rows=[
                    limit_row("600002", "样本B", "机器人", "093200", 0, 2_000_000_000, 10_000_000_000, 200_000_000, 6.0),
                ],
                kline_analysis_by_code={
                    "600002": kline_result("600002", 30, "exhaustion", ["高位衰竭"]),
                },
            )
        )

        self.assertEqual(len(result.core_candidates), 0)
        self.assertEqual(result.candidates[0]["candidate_status"], "blocked")
        self.assertLessEqual(result.candidates[0]["close_limit_probability"], 18)


def market_context():
    return {
        "trade_date": "2026-06-30",
        "market_regime": "修复",
        "market_score": 72,
        "attack_level": "标准出手",
        "allow_trade": True,
        "max_position_pct": 0.15,
        "risk_flags": [],
    }


def theme_context():
    theme = {
        "trade_date": "2026-06-30",
        "rank": 1,
        "theme_name": "机器人",
        "status": "pass",
        "score": 86,
        "risk_flags": [],
        "metrics": {"max_consecutive_boards": 2},
        "member_codes": ["600001", "600002"],
        "member_names": ["样本A", "样本B"],
    }
    return {
        "next_context": {
            "allow_trade": True,
            "allowed_themes": ["机器人"],
            "watch_themes": [],
            "blocked_themes": [],
        },
        "signals": {"themes": [theme]},
        "selected_themes": [theme],
        "watch_themes": [],
        "blocked_themes": [],
        "risk_flags": [],
    }


def limit_row(code, name, industry, first_time, failed, amount, float_mcap, seal, turnover):
    return {
        "trade_date": "2026-06-30",
        "code": code,
        "name": name,
        "industry": industry,
        "latest_price": "12.34",
        "amount_yuan": amount,
        "float_market_cap_yuan": float_mcap,
        "total_market_cap_yuan": float_mcap * 1.2,
        "turnover_pct": turnover,
        "consecutive_boards": 1,
        "first_limit_time": first_time,
        "last_limit_time": first_time,
        "seal_amount_yuan": seal,
        "failed_open_count": failed,
    }


def kline_result(code, score, phase, risk_flags):
    return {
        "trade_date": "2026-06-30",
        "code": code,
        "name": "样本",
        "kline_score": score,
        "cycle_phase": phase,
        "trend_structure": "ma_bullish",
        "volume_price_state": "healthy_volume_breakout",
        "price_position_state": "platform_breakout",
        "limit_memory_state": "fresh_start",
        "component_scores": {
            "cycle_phase": 19,
            "trend_structure": 12,
            "volume_price": 15,
            "limit_memory": 6,
            "risk_penalty": -10 if risk_flags else 0,
        },
        "risk_flags": risk_flags,
        "probability_caps": {
            "close_limit_probability_cap_pct": 18.0 if "高位衰竭" in risk_flags else None,
            "reason": "高位衰竭" if "高位衰竭" in risk_flags else "",
        },
        "probability_estimates": {
            "close_limit_probability_pct": 18.0 if "高位衰竭" in risk_flags else 58.0,
        },
    }


if __name__ == "__main__":
    unittest.main()
