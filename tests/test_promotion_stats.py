import csv
import tempfile
import unittest
from pathlib import Path

from limit_lock.output_paths import market_cycle_output_dir
from limit_lock.promotion_stats import build_promotion_stats, update_promotion_stats_csv


class PromotionStatsTest(unittest.TestCase):
    def test_builds_promotion_stats_from_market_cycle_outputs(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            build_outputs(root)

            stats = build_promotion_stats(root, "2026-07-01", updated_at="2026-07-01T15:30:00")

            self.assertEqual(stats.trade_date, "2026-07-01")
            self.assertEqual(stats.previous_trade_date, "2026-06-30")
            self.assertEqual(stats.yesterday_limit_up_count, 3)
            self.assertEqual(stats.today_limit_up_count, 4)
            self.assertEqual(stats.today_continuation_count, 2)
            self.assertEqual(stats.continuation_rate_pct, 66.67)
            self.assertEqual(stats.first_board_count, 2)
            self.assertEqual(stats.highest_consecutive_boards, 3)

    def test_update_promotion_stats_csv_upserts_rows(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            build_outputs(root)
            summary_csv = root / "stats.csv"

            first = update_promotion_stats_csv(root, summary_csv=summary_csv)
            second = update_promotion_stats_csv(root, summary_csv=summary_csv, trade_date="2026-07-01")

            self.assertEqual(first["updated_count"], 2)
            self.assertEqual(second["updated_count"], 1)
            with summary_csv.open("r", encoding="utf-8-sig", newline="") as file:
                rows = list(csv.DictReader(file))

            self.assertEqual([row["trade_date"] for row in rows], ["2026-06-30", "2026-07-01"])
            row = rows[1]
            self.assertEqual(row["yesterday_limit_up_count"], "3")
            self.assertEqual(row["today_continuation_count"], "2")
            self.assertEqual(row["continuation_rate_pct"], "66.67")


def build_outputs(root: Path):
    build_market_day(
        root,
        "2026-06-30",
        limit_up_rows=[
            limit_up("600001", 1),
            limit_up("600002", 1),
            limit_up("600003", 2),
        ],
        feedback_rows=[],
    )
    build_market_day(
        root,
        "2026-07-01",
        limit_up_rows=[
            limit_up("600001", 2),
            limit_up("600004", 1),
            limit_up("600005", 3),
            limit_up("600006", 1),
        ],
        feedback_rows=[
            feedback("2026-07-01", "2026-06-30", "600001", True),
            feedback("2026-07-01", "2026-06-30", "600002", False),
            feedback("2026-07-01", "2026-06-30", "600003", True),
        ],
    )


def build_market_day(root: Path, trade_date: str, limit_up_rows, feedback_rows):
    market_dir = market_cycle_output_dir(root, trade_date)
    market_dir.mkdir(parents=True)
    write_csv(market_dir / "limit_up_pool.csv", limit_up_rows)
    write_csv(market_dir / "previous_limit_feedback.csv", feedback_rows)


def limit_up(code: str, boards: int):
    return {
        "trade_date": "2026-07-01",
        "code": code,
        "name": f"样本{code[-1]}",
        "consecutive_boards": boards,
    }


def feedback(trade_date: str, previous_trade_date: str, code: str, promoted: bool):
    return {
        "trade_date": trade_date,
        "previous_trade_date": previous_trade_date,
        "code": code,
        "name": f"样本{code[-1]}",
        "is_promoted": promoted,
    }


def write_csv(path: Path, rows):
    fieldnames = sorted({key for row in rows for key in row.keys()}) if rows else ["code"]
    with path.open("w", encoding="utf-8", newline="") as file:
        writer = csv.DictWriter(file, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)


if __name__ == "__main__":
    unittest.main()
