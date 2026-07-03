import importlib.util
import json
from pathlib import Path
import tempfile
import unittest


SCRIPT_PATH = Path(__file__).resolve().parents[1] / "scripts" / "serve_market_cycle_dashboard.py"
SPEC = importlib.util.spec_from_file_location("serve_market_cycle_dashboard", SCRIPT_PATH)
dashboard = importlib.util.module_from_spec(SPEC)
assert SPEC.loader is not None
SPEC.loader.exec_module(dashboard)


class MarketCycleDashboardTest(unittest.TestCase):
    def test_load_market_cycle_rows_reads_daily_result_files(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            result_dir = Path(temp_dir) / "20260702" / "1_market_cycle"
            result_dir.mkdir(parents=True)
            (result_dir / "result.json").write_text(
                json.dumps(
                    {
                        "score": 42.5,
                        "regime": "发酵期",
                        "macro_score": 61.25,
                        "macro_regime": "增量题材牛",
                        "macro_position_limit": 1.0,
                        "allow_trade": True,
                        "attack_level": "标准出手",
                        "risk_flags": ["样本风险"],
                    },
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )

            rows = dashboard.load_market_cycle_rows(Path(temp_dir))

        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["trade_date"], "2026-07-02")
        self.assertEqual(rows[0]["sentiment_score"], 42.5)
        self.assertEqual(rows[0]["sentiment_regime"], "发酵期")
        self.assertEqual(rows[0]["macro_score"], 61.25)
        self.assertEqual(rows[0]["macro_regime"], "增量题材牛")
        self.assertEqual(rows[0]["risk_flags"], ["样本风险"])


if __name__ == "__main__":
    unittest.main()
