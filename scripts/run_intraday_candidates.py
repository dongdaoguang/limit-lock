#!/usr/bin/env python3
"""Run intraday candidate stock pool generation from upstream outputs."""

from __future__ import annotations

import argparse
import logging

from limit_lock.intraday_candidates_job import DailyIntradayCandidatesJob


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Run intraday candidate stock selection.")
    parser.add_argument("--date", dest="trade_date", default=None, help="Trade date, YYYY-MM-DD or YYYYMMDD.")
    parser.add_argument("--output-root", default="outputs", help="Output root directory.")
    parser.add_argument("--kline-csv", default=None, help="Raw candidate K-line CSV for post-screen review.")
    parser.add_argument("--log-level", default="INFO", help="Python logging level.")
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    logging.basicConfig(
        level=getattr(logging, str(args.log_level).upper(), logging.INFO),
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
    )
    DailyIntradayCandidatesJob().run(
        trade_date=args.trade_date,
        output_root=args.output_root,
        kline_csv=args.kline_csv,
    )


if __name__ == "__main__":
    main()
