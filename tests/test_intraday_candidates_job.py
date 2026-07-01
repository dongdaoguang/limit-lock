import csv
import json
import tempfile
import unittest
from datetime import date, timedelta
from pathlib import Path

from limit_lock.intraday_candidates_job import DailyIntradayCandidatesJob, ensure_candidate_kline_csv
from limit_lock.output_paths import (
    intraday_candidates_output_dir,
    kline_cache_output_dir,
    market_cycle_output_dir,
    stock_kline_analysis_output_dir,
    theme_selection_output_dir,
)


class IntradayCandidatesJobTest(unittest.TestCase):
    def test_job_writes_candidates_and_decision_trace(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            build_upstream_outputs(root)

            output = DailyIntradayCandidatesJob().run(
                trade_date="2026-06-30",
                output_root=root,
            )

            output_dir = intraday_candidates_output_dir(root, "2026-06-30")
            candidates_path = output_dir / "candidates.csv"
            top5_path = output_dir / "top5_recommendations.csv"
            trace_path = output_dir / "intraday_candidates_decision_trace.csv"
            kline_path = stock_kline_analysis_output_dir(root, "2026-06-30") / "stock_kline_analysis.csv"
            self.assertTrue(candidates_path.exists())
            self.assertTrue(top5_path.exists())
            self.assertTrue(trace_path.exists())
            self.assertTrue(kline_path.exists())
            self.assertIn("600001", output["result"]["candidate_by_code"])

            with candidates_path.open("r", encoding="utf-8-sig", newline="") as file:
                rows = list(csv.DictReader(file))
            self.assertEqual(rows[0]["code"], "600001")
            self.assertNotEqual(rows[0]["close_limit_probability"], "")

            with top5_path.open("r", encoding="utf-8-sig", newline="") as file:
                top5_rows = list(csv.DictReader(file))
            self.assertEqual(len(top5_rows), 1)
            self.assertEqual(top5_rows[0]["code"], "600001")
            self.assertIn(top5_rows[0]["candidate_status"], {"core", "watch"})

            with trace_path.open("r", encoding="utf-8-sig", newline="") as file:
                trace_rows = list(csv.DictReader(file))
            self.assertTrue(any(row["indicator"] == "market_context" for row in trace_rows))
            self.assertTrue(any(row["row_type"] == "probability" for row in trace_rows))

    def test_ensure_candidate_kline_csv_fetches_when_default_cache_missing(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)

            def fake_fetcher(output_root: Path, trade_date: str) -> None:
                kline_dir = kline_cache_output_dir(output_root, trade_date)
                kline_dir.mkdir(parents=True)
                write_csv(kline_dir / "all_candidate_kline.csv", build_kline_rows())

            path = ensure_candidate_kline_csv(root, "2026-06-30", fetcher=fake_fetcher)

            self.assertEqual(path, kline_cache_output_dir(root, "2026-06-30") / "all_candidate_kline.csv")
            self.assertTrue(path.exists())


def build_upstream_outputs(root: Path):
    market_dir = market_cycle_output_dir(root, "2026-06-30")
    theme_dir = theme_selection_output_dir(root, "2026-06-30")
    kline_cache_dir = kline_cache_output_dir(root, "2026-06-30")
    market_dir.mkdir(parents=True)
    theme_dir.mkdir(parents=True)
    kline_cache_dir.mkdir(parents=True)

    write_json(
        market_dir / "result.json",
        {
            "next_context": {
                "trade_date": "2026-06-30",
                "market_regime": "修复",
                "market_score": 72,
                "attack_level": "标准出手",
                "allow_trade": True,
                "max_position_pct": 0.15,
                "risk_flags": [],
            }
        },
    )
    theme = {
        "trade_date": "2026-06-30",
        "rank": 1,
        "theme_name": "机器人",
        "status": "pass",
        "score": 86,
        "risk_flags": [],
        "metrics": {"max_consecutive_boards": 2},
        "member_codes": ["600001"],
        "member_names": ["样本A"],
    }
    write_json(
        theme_dir / "result.json",
        {
            "next_context": {"allow_trade": True, "allowed_themes": ["机器人"]},
            "signals": {"themes": [theme]},
            "selected_themes": [theme],
            "watch_themes": [],
            "blocked_themes": [],
            "risk_flags": [],
        },
    )
    write_csv(kline_cache_dir / "all_candidate_kline.csv", build_kline_rows())
    write_csv(
        market_dir / "limit_up_pool.csv",
        [
            {
                "trade_date": "2026-06-30",
                "code": "600001",
                "name": "样本A",
                "industry": "机器人",
                "latest_price": "12.34",
                "amount_yuan": "2000000000",
                "float_market_cap_yuan": "10000000000",
                "total_market_cap_yuan": "12000000000",
                "turnover_pct": "6",
                "consecutive_boards": "1",
                "first_limit_time": "093200",
                "last_limit_time": "093200",
                "seal_amount_yuan": "200000000",
                "failed_open_count": "0",
            }
        ],
    )
    for name in [
        "previous_limit_feedback.csv",
        "failed_limit_up_pool.csv",
        "limit_down_pool.csv",
        "limit_down_detected_from_snapshot.csv",
        "market_breadth_snapshot.csv",
    ]:
        write_csv(market_dir / name, [])


def write_json(path: Path, payload):
    path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")


def write_csv(path: Path, rows):
    fieldnames = sorted({key for row in rows for key in row.keys()}) if rows else ["code"]
    with path.open("w", encoding="utf-8", newline="") as file:
        writer = csv.DictWriter(file, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)


def build_kline_rows():
    rows = []
    start = date(2026, 3, 23)
    close = 10.0
    for index in range(100):
        current_date = start + timedelta(days=index)
        previous_close = close
        close = round(previous_close * (1.002 + (0.001 if index % 7 == 0 else 0.0)), 2)
        if index == 99:
            close = round(previous_close * 1.1, 2)
        open_price = round(previous_close * (1.0 + (0.01 if index == 99 else -0.002)), 2)
        high = round(max(open_price, close) * (1.002 if index != 99 else 1.0), 2)
        low = round(min(open_price, close) * 0.995, 2)
        rows.append(
            {
                "trade_date": current_date.strftime("%Y-%m-%d"),
                "code": "600001",
                "name": "样本A",
                "open": open_price,
                "high": high,
                "low": low,
                "close": close,
                "volume": 1000000 + index * 10000,
                "amount": 100000000 + index * 1000000 + (150000000 if index == 99 else 0),
                "turnover_pct": 3.0 + (3.0 if index == 99 else 0.1),
            }
        )
    return rows


if __name__ == "__main__":
    unittest.main()
