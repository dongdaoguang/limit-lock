import csv
import tempfile
import unittest
from pathlib import Path

from limit_lock.candidate_validation_job import DailyCandidateValidationJob
from limit_lock.output_paths import candidate_validation_output_dir, intraday_candidates_output_dir, market_cycle_output_dir


class CandidateValidationJobTest(unittest.TestCase):
    def test_validates_closed_failed_and_no_touch_candidates(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            build_outputs(root)

            output = DailyCandidateValidationJob().run(
                selection_date="2026-06-30",
                validation_date="2026-07-01",
                output_root=root,
            )

            output_dir = candidate_validation_output_dir(root, "2026-07-01")
            validation_path = output_dir / "candidate_validation.csv"
            summary_path = output_dir / "candidate_validation_summary.csv"
            self.assertTrue(validation_path.exists())
            self.assertTrue(summary_path.exists())
            self.assertEqual(output["summary"]["sample_count"], 3)
            self.assertEqual(output["summary"]["close_limit_hits"], 1)
            self.assertEqual(output["summary"]["touch_limit_hits"], 2)

            with validation_path.open("r", encoding="utf-8-sig", newline="") as file:
                rows = list(csv.DictReader(file))

            self.assertEqual(rows[0]["actual_outcome"], "closed_limit")
            self.assertEqual(rows[0]["close_limit_hit"], "True")
            self.assertEqual(rows[1]["actual_outcome"], "failed_limit")
            self.assertEqual(rows[1]["touch_limit_hit"], "True")
            self.assertTrue(rows[2]["actual_outcome"].startswith("no_touch"))


def build_outputs(root: Path):
    selection_dir = intraday_candidates_output_dir(root, "2026-06-30")
    validation_market_dir = market_cycle_output_dir(root, "2026-07-01")
    selection_dir.mkdir(parents=True)
    validation_market_dir.mkdir(parents=True)

    write_csv(
        selection_dir / "top5_recommendations.csv",
        [
            pick("600001", "样本A", 1),
            pick("600002", "样本B", 2),
            pick("600003", "样本C", 3),
        ],
    )
    write_csv(
        validation_market_dir / "limit_up_pool.csv",
        [
            {
                "trade_date": "2026-07-01",
                "code": "600001",
                "name": "样本A",
                "latest_price": "11",
                "change_pct": "10",
                "first_limit_time": "093200",
                "last_limit_time": "093200",
                "failed_open_count": "0",
                "consecutive_boards": "2",
                "seal_amount_yuan": "200000000",
                "float_market_cap_yuan": "10000000000",
                "turnover_pct": "6",
                "amount_yuan": "2000000000",
                "industry": "机器人",
            }
        ],
    )
    write_csv(
        validation_market_dir / "failed_limit_up_pool.csv",
        [
            {
                "trade_date": "2026-07-01",
                "code": "600002",
                "name": "样本B",
                "latest_price": "10.5",
                "change_pct": "7",
                "first_limit_time": "100100",
                "failed_open_count": "3",
                "turnover_pct": "12",
                "amount_yuan": "1000000000",
                "industry": "机器人",
            }
        ],
    )
    write_csv(
        validation_market_dir / "market_breadth_snapshot.csv",
        [
            {
                "trade_date": "2026-07-01",
                "code": "600003",
                "name": "样本C",
                "latest_price": "9.8",
                "change_pct": "-1",
                "turnover_pct": "5",
                "amount_yuan": "500000000",
            }
        ],
    )


def pick(code, name, rank):
    return {
        "trade_date": "2026-06-30",
        "candidate_rank": rank,
        "candidate_status": "watch",
        "code": code,
        "name": name,
        "theme_name": "机器人",
        "candidate_score": "70",
        "close_limit_probability": "30",
        "touch_limit_probability": "40",
        "promotion_probability": "30",
        "preliminary_score": "70",
        "kline_score": "70",
        "stock_role": "front_runner",
        "kline_cycle_phase": "main_rising",
    }


def write_csv(path: Path, rows):
    fieldnames = sorted({key for row in rows for key in row.keys()}) if rows else ["code"]
    with path.open("w", encoding="utf-8", newline="") as file:
        writer = csv.DictWriter(file, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)


if __name__ == "__main__":
    unittest.main()
