import argparse
import importlib.util
from pathlib import Path
import unittest


SCRIPT_PATH = Path(__file__).resolve().parents[1] / "scripts" / "run_market_cycle.py"
SPEC = importlib.util.spec_from_file_location("run_market_cycle_script", SCRIPT_PATH)
run_market_cycle = importlib.util.module_from_spec(SPEC)
assert SPEC.loader is not None
SPEC.loader.exec_module(run_market_cycle)


class FakeFetcher:
    def __init__(self, rows_by_pool=None):
        self.rows_by_pool = rows_by_pool or {}
        self.calls = []

    def fetch_limit_pool(self, pool_name, trade_date):
        self.calls.append((pool_name, trade_date))
        rows = self.rows_by_pool.get(pool_name, [])
        return {"data": {"pool": rows}}


class RunMarketCycleScriptTest(unittest.TestCase):
    def test_iter_trade_date_candidates_includes_bounds(self):
        self.assertEqual(
            run_market_cycle.iter_trade_date_candidates("2026-06-28", "2026-07-01"),
            ["2026-06-28", "2026-06-29", "2026-06-30", "2026-07-01"],
        )

    def test_resolve_requested_dates_rejects_mixed_single_and_range(self):
        args = argparse.Namespace(date="2026-06-30", start_date="2026-06-28", end_date="2026-07-01")

        with self.assertRaises(ValueError):
            run_market_cycle.resolve_requested_dates(args)

    def test_weekend_skip_does_not_probe_network(self):
        fetcher = FakeFetcher()

        skip, reason = run_market_cycle.should_skip_trade_date(fetcher, "2026-06-28", True)

        self.assertTrue(skip)
        self.assertEqual(reason, "weekend")
        self.assertEqual(fetcher.calls, [])

    def test_weekday_empty_pools_are_skipped(self):
        fetcher = FakeFetcher()

        skip, reason = run_market_cycle.should_skip_trade_date(fetcher, "2026-06-29", True)

        self.assertTrue(skip)
        self.assertEqual(reason, "empty_limit_pools")
        self.assertEqual(len(fetcher.calls), 3)

    def test_weekday_pool_activity_runs(self):
        fetcher = FakeFetcher({"limit_up": [{"c": "600001", "n": "样本"}]})

        skip, reason = run_market_cycle.should_skip_trade_date(fetcher, "2026-06-29", True)

        self.assertFalse(skip)
        self.assertEqual(reason, "")
        self.assertEqual(fetcher.calls, [("limit_up", "2026-06-29")])


if __name__ == "__main__":
    unittest.main()
