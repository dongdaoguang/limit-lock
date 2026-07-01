#!/usr/bin/env python3
"""Fetch previous limit-up feedback and save CSV."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from limit_lock.market_cycle_job import (
    EastmoneyMarketDataFetcher,
    extract_pool_rows,
    fetch_previous_limit_up_payload,
    normalize_previous_limit_feedback_rows,
    normalize_trade_date,
    save_previous_limit_feedback_csv,
    write_json,
)
from limit_lock.output_paths import market_cycle_output_dir


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--date", default=None, help="Trade date, YYYY-MM-DD or YYYYMMDD")
    parser.add_argument(
        "--previous-date",
        default=None,
        help="Previous trade date, YYYY-MM-DD or YYYYMMDD. If omitted, infer from index klines.",
    )
    parser.add_argument("--output-root", default="outputs")
    args = parser.parse_args()

    trade_date = normalize_trade_date(args.date)
    output_dir = market_cycle_output_dir(args.output_root, trade_date)
    output_dir.mkdir(parents=True, exist_ok=True)

    fetcher = EastmoneyMarketDataFetcher()
    index_klines = fetcher.fetch_index_klines()
    if args.previous_date:
        previous_trade_date = normalize_trade_date(args.previous_date)
        previous_limit_payload = fetcher.fetch_limit_pool("limit_up", previous_trade_date)
    else:
        previous_trade_date, previous_limit_payload = fetch_previous_limit_up_payload(
            fetcher,
            trade_date,
            index_klines,
        )
    today_limit_payload = fetcher.fetch_limit_pool("limit_up", trade_date)
    all_a_snapshot_payload = fetcher.fetch_all_a_snapshot()

    csv_file = save_previous_limit_feedback_csv(
        output_dir,
        trade_date,
        previous_trade_date or "",
        previous_limit_payload,
        all_a_snapshot_payload,
        today_limit_payload,
    )
    rows = normalize_previous_limit_feedback_rows(
        trade_date,
        previous_trade_date or "",
        previous_limit_payload,
        all_a_snapshot_payload,
        today_limit_payload,
    )

    note = ""
    if not previous_trade_date:
        note = "未能从指数日 K 或最近日期涨停池推断上一交易日；CSV 仅包含表头，不使用估算数据填充。"
    elif not rows:
        note = "上一交易日涨停池或今日快照未返回可匹配明细；CSV 仅包含表头，不使用估算数据填充。"

    manifest = {
        "package": "previous_limit_feedback",
        "trade_date": trade_date,
        "previous_trade_date": previous_trade_date,
        "status": "ok" if previous_trade_date and rows else "empty_or_unavailable",
        "row_count": len(rows),
        "previous_limit_up_count": len(extract_pool_rows(previous_limit_payload)),
        "matched_snapshot_count": sum(1 for row in rows if row["feedback_status"] != "no_snapshot"),
        "promoted_count": sum(1 for row in rows if row["is_promoted"]),
        "high_board_negative_count": sum(1 for row in rows if row["is_high_board_negative"]),
        "source": "eastmoney_previous_limit_up_pool_plus_current_snapshot",
        "csv_file": csv_file,
        "note": note,
    }

    manifest_file = output_dir / "previous_limit_feedback_manifest.json"
    write_json(manifest_file, manifest)

    print(json.dumps({**manifest, "manifest_file": str(manifest_file)}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
