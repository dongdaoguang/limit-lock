#!/usr/bin/env python3
"""Fetch index turnover snapshot and save CSV."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from limit_lock.market_cycle_job import (
    EastmoneyMarketDataFetcher,
    normalize_index_turnover_snapshot_rows,
    normalize_trade_date,
    save_index_turnover_snapshot_csv,
    summarize_index_turnover_snapshot,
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
    payload = fetcher.fetch_index_turnover_snapshot()
    csv_file = save_index_turnover_snapshot_csv(output_dir, trade_date, payload)
    rows = normalize_index_turnover_snapshot_rows(trade_date, payload)
    summary = summarize_index_turnover_snapshot(rows)

    manifest = {
        "package": "index_turnover_snapshot",
        "trade_date": trade_date,
        "status": "ok" if summary["row_count"] > 0 else "empty_or_unavailable",
        "source": payload.get("source", "tencent_index_quote"),
        "csv_file": csv_file,
        **summary,
        "note": ""
        if summary["row_count"] > 0
        else "指数行情接口未返回成交额快照；CSV 仅包含表头，不使用估算数据填充。",
    }

    manifest_file = output_dir / "index_turnover_snapshot_manifest.json"
    write_json(manifest_file, manifest)

    print(json.dumps({**manifest, "manifest_file": str(manifest_file)}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
