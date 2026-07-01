#!/usr/bin/env python3
"""Validate selected candidate stocks against next-day limit-up outcomes."""

from __future__ import annotations

import argparse
import json
import logging

from limit_lock.candidate_validation_job import DailyCandidateValidationJob


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Validate candidate recommendations using next-day market-cycle data.")
    parser.add_argument("--selection-date", required=True, help="Recommendation date, YYYY-MM-DD or YYYYMMDD.")
    parser.add_argument("--validation-date", required=True, help="Validation date, YYYY-MM-DD or YYYYMMDD.")
    parser.add_argument("--output-root", default="outputs", help="Workflow output root directory.")
    parser.add_argument("--selection-csv", default=None, help="Optional recommendation CSV. Defaults to top5_recommendations.csv.")
    parser.add_argument("--log-level", default="INFO", help="Python logging level.")
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    logging.basicConfig(
        level=getattr(logging, str(args.log_level).upper(), logging.INFO),
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
    )
    output = DailyCandidateValidationJob().run(
        selection_date=args.selection_date,
        validation_date=args.validation_date,
        output_root=args.output_root,
        selection_csv=args.selection_csv,
    )
    print(json.dumps(output["manifest"], ensure_ascii=False, indent=2))
    print(json.dumps(output["summary"], ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
