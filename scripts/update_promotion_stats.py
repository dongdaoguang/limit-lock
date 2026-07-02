#!/usr/bin/env python3
"""Update incremental limit-up continuation statistics from output packages."""

from __future__ import annotations

import argparse
import json

from limit_lock.promotion_stats import update_promotion_stats_csv


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Update limit-up continuation-rate statistics CSV.")
    parser.add_argument("--date", dest="trade_date", default=None, help="Optional trade date, YYYY-MM-DD or YYYYMMDD.")
    parser.add_argument("--output-root", default="outputs", help="Workflow output root directory.")
    parser.add_argument(
        "--summary-csv",
        default=None,
        help="Output CSV path. Defaults to outputs/limit_up_promotion_stats.csv.",
    )
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    result = update_promotion_stats_csv(
        output_root=args.output_root,
        summary_csv=args.summary_csv,
        trade_date=args.trade_date,
    )
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
