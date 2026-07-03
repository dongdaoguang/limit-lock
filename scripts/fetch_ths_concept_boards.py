#!/usr/bin/env python3
"""Fetch Tonghuashun concept-board performance and save CSV."""

from __future__ import annotations

import argparse
import json

from limit_lock.ths_concept_boards import PERIOD_URL_BY_NAME, write_ths_concept_board_package


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--date", default=None, help="Trade date, YYYY-MM-DD or YYYYMMDD")
    parser.add_argument("--output-root", default="outputs")
    parser.add_argument(
        "--period",
        default="realtime",
        choices=sorted(PERIOD_URL_BY_NAME.keys()),
        help="Concept fund-flow period; realtime is the intraday/current-day ranking.",
    )
    parser.add_argument("--hexin-v", default=None, help="Optional Tonghuashun hexin-v / Cookie v value")
    parser.add_argument("--ths-js-path", default=None, help="Optional path to Tonghuashun ths.js signer")
    parser.add_argument("--no-summary", action="store_true", help="Skip q.10jqka.com.cn concept metadata supplement")
    parser.add_argument("--max-pages", type=int, default=None, help="Debug limit for pages fetched")
    args = parser.parse_args()

    output = write_ths_concept_board_package(
        trade_date=args.date,
        output_root=args.output_root,
        period=args.period,
        include_summary=not args.no_summary,
        hexin_v=args.hexin_v,
        ths_js_path=args.ths_js_path,
        max_pages=args.max_pages,
    )
    print(json.dumps(output["manifest"], ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
