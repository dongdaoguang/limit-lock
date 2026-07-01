#!/usr/bin/env python3
"""Fetch limit-risk pools and save CSV files."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from limit_lock.market_cycle_job import (
    EastmoneyMarketDataFetcher,
    detect_limit_down_rows_from_snapshot,
    extract_pool_rows,
    normalize_trade_date,
    save_failed_limit_up_pool_csv,
    save_limit_down_detected_from_snapshot_csv,
    save_limit_down_pool_csv,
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

    limit_down_payload = fetcher.fetch_limit_pool("limit_down", trade_date)
    failed_limit_up_payload = fetcher.fetch_limit_pool("failed_limit_up", trade_date)
    all_a_snapshot_payload = fetcher.fetch_all_a_snapshot()

    limit_down_csv_file = save_limit_down_pool_csv(output_dir, trade_date, limit_down_payload)
    detected_limit_down_csv_file = save_limit_down_detected_from_snapshot_csv(
        output_dir,
        trade_date,
        all_a_snapshot_payload,
    )
    failed_limit_up_csv_file = save_failed_limit_up_pool_csv(
        output_dir, trade_date, failed_limit_up_payload
    )

    limit_down_count = len(extract_pool_rows(limit_down_payload))
    detected_limit_down_count = len(
        detect_limit_down_rows_from_snapshot(trade_date, all_a_snapshot_payload.get("rows", []))
    )
    failed_limit_up_count = len(extract_pool_rows(failed_limit_up_payload))
    manifest = {
        "package": "limit_risk_pool",
        "trade_date": trade_date,
        "status": "ok"
        if limit_down_payload.get("rc") == 0 and failed_limit_up_payload.get("rc") == 0
        else "partial_or_unavailable",
        "source": "eastmoney_limit_risk_pools",
        "limit_down": {
            "source": "eastmoney_getTopicDTPool",
            "row_count": limit_down_count,
            "csv_file": limit_down_csv_file,
        },
        "limit_down_detected_from_snapshot": {
            "source": all_a_snapshot_payload.get("source", "snapshot_limit_down_detection"),
            "row_count": detected_limit_down_count,
            "csv_file": detected_limit_down_csv_file,
        },
        "failed_limit_up": {
            "source": "eastmoney_getTopicZBPool",
            "row_count": failed_limit_up_count,
            "csv_file": failed_limit_up_csv_file,
        },
        "note": "",
    }
    if manifest["status"] != "ok":
        manifest["note"] = "至少一个真实风险池接口未正常返回；CSV 不使用估算数据填充。"

    manifest_file = output_dir / "limit_risk_pool_manifest.json"
    write_json(manifest_file, manifest)

    print(json.dumps({**manifest, "manifest_file": str(manifest_file)}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
