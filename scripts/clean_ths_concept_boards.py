#!/usr/bin/env python3
"""Clean Tonghuashun concept-board CSV without changing concept names."""

from __future__ import annotations

import argparse
import json

from limit_lock.concept_board_cleaning import clean_ths_concept_board_csv


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--date", default=None, help="Trade date, YYYY-MM-DD or YYYYMMDD")
    parser.add_argument("--output-root", default="outputs")
    parser.add_argument("--period", default="realtime")
    parser.add_argument("--input-csv", default=None, help="Optional raw Tonghuashun concept-board CSV path")
    args = parser.parse_args()

    output = clean_ths_concept_board_csv(
        input_csv=args.input_csv,
        trade_date=args.date,
        output_root=args.output_root,
        period=args.period,
    )
    print(json.dumps(output["manifest"], ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()

