#!/usr/bin/env python3
"""Run stock K-line analysis from a local K-line CSV."""

from __future__ import annotations

import argparse
import logging

from limit_lock.stock_kline_analysis_job import DailyStockKlineAnalysisJob


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Run stock K-line cycle analysis.")
    parser.add_argument("--date", dest="trade_date", default=None, help="Trade date, YYYY-MM-DD or YYYYMMDD.")
    parser.add_argument("--kline-csv", required=True, help="CSV containing historical K-line rows grouped by code.")
    parser.add_argument("--output-root", default="outputs", help="Output root directory.")
    parser.add_argument("--limit-up-csv", default=None, help="Optional limit-up pool CSV for current limit context.")
    parser.add_argument("--failed-limit-up-csv", default=None, help="Optional failed limit-up CSV for historical risk context.")
    parser.add_argument("--previous-feedback-csv", default=None, help="Optional previous limit feedback CSV.")
    parser.add_argument("--log-level", default="INFO", help="Python logging level.")
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    logging.basicConfig(
        level=getattr(logging, str(args.log_level).upper(), logging.INFO),
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
    )
    DailyStockKlineAnalysisJob().run(
        trade_date=args.trade_date,
        kline_csv=args.kline_csv,
        output_root=args.output_root,
        limit_up_csv=args.limit_up_csv,
        failed_limit_up_csv=args.failed_limit_up_csv,
        previous_feedback_csv=args.previous_feedback_csv,
    )


if __name__ == "__main__":
    main()
