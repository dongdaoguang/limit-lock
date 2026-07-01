import csv
import tempfile
import unittest
from pathlib import Path

from limit_lock.output_paths import stock_kline_analysis_output_dir
from limit_lock.stock_kline_analysis_job import DailyStockKlineAnalysisJob


class StockKlineAnalysisJobTest(unittest.TestCase):
    def test_job_writes_analysis_and_decision_trace_csvs(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            output_root = Path(temp_dir)
            kline_csv = output_root / "kline.csv"
            write_kline_csv(kline_csv, build_breakout_rows("600001", "样本A", "2026-07-01"))

            output = DailyStockKlineAnalysisJob().run(
                trade_date="2026-07-01",
                kline_csv=kline_csv,
                output_root=output_root,
            )

            analysis_dir = stock_kline_analysis_output_dir(output_root, "2026-07-01")
            analysis_path = analysis_dir / "stock_kline_analysis.csv"
            trace_path = analysis_dir / "stock_kline_analysis_decision_trace.csv"
            self.assertTrue(analysis_path.exists())
            self.assertTrue(trace_path.exists())
            self.assertIn("600001", output["result"]["analysis_by_code"])

            with analysis_path.open("r", encoding="utf-8-sig", newline="") as file:
                rows = list(csv.DictReader(file))

            self.assertEqual(rows[0]["code"], "600001")
            self.assertGreater(float(rows[0]["kline_score"]), 0)
            self.assertEqual(rows[0]["kline_model_version"], "v2")
            self.assertNotEqual(rows[0]["close_limit_probability_pct"], "")
            self.assertIn("volatility_compression_state", rows[0])

            with trace_path.open("r", encoding="utf-8-sig", newline="") as file:
                trace_rows = list(csv.DictReader(file))

            self.assertTrue(any(row["indicator"] == "cycle_phase" for row in trace_rows))
            self.assertTrue(any(row["indicator"] == "chip_pressure" for row in trace_rows))
            self.assertTrue(any(row["row_type"] == "decision" for row in trace_rows))


def write_kline_csv(path, rows):
    fieldnames = [
        "trade_date",
        "code",
        "name",
        "open",
        "high",
        "low",
        "close",
        "volume",
        "amount",
        "turnover_pct",
        "is_limit_up",
    ]
    with path.open("w", encoding="utf-8", newline="") as file:
        writer = csv.DictWriter(file, fieldnames=fieldnames)
        writer.writeheader()
        for row in rows:
            writer.writerow({field: row.get(field, "") for field in fieldnames})


def build_breakout_rows(code, name, trade_date):
    rows = []
    price = 10.0
    for index in range(79):
        price += 0.015
        rows.append(kline_row(code, name, f"2026-05-{index + 1:02d}", price, 100000000))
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
