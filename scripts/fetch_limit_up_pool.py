#!/usr/bin/env python3
"""Fetch the limit-up pool package and save CSV."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from limit_lock.market_cycle_job import (
    EastmoneyMarketDataFetcher,
    extract_pool_rows,
    normalize_trade_date,
    save_limit_up_pool_csv,
    write_json,
)
from limit_lock.output_paths import market_cycle_output_dir


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--date", default=None, help="Trade date, YYYY-MM-DD or YYYYMMDD")
    parser.add_argument("--output-root", default="outputs")
    args = parser.parse_args()

    trade_date = normalize_trade_date(args.date)
    output_dir = market_cycle_output_dir(args.output_root, trade_date)
    output_dir.mkdir(parents=True, exist_ok=True)

    fetcher = EastmoneyMarketDataFetcher()
    payload = fetcher.fetch_limit_pool("limit_up", trade_date)
    csv_file = save_limit_up_pool_csv(output_dir, trade_date, payload)
    row_count = len(extract_pool_rows(payload))
    status = "ok" if payload.get("rc") == 0 and row_count > 0 else "empty_or_unavailable"

    manifest = {
        "package": "limit_up_pool",
        "trade_date": trade_date,
        "status": status,
        "row_count": row_count,
        "source": "eastmoney_getTopicZTPool",
        "csv_file": csv_file,
        "note": "" if status == "ok" else "接口未返回涨停池明细；CSV 仅包含表头，不使用估算数据填充。",
    }
    manifest_file = output_dir / "limit_up_pool_manifest.json"
    write_json(manifest_file, manifest)

    print(json.dumps({**manifest, "manifest_file": str(manifest_file)}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
