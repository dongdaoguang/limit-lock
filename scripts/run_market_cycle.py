#!/usr/bin/env python3
"""Collect data and run the daily market cycle analyzer."""

from __future__ import annotations

import argparse
from datetime import date, timedelta
import json
import logging
from pathlib import Path
import sys

from limit_lock.market_cycle_job import (
    DailyMarketCycleJob,
    EastmoneyMarketDataFetcher,
    extract_pool_rows,
    normalize_trade_date,
)
from limit_lock.output_paths import market_cycle_output_dir


class ConsoleLogFormatter(logging.Formatter):
    RESET = "\033[0m"
    RED = "\033[31m"
    GREEN = "\033[32m"
    YELLOW = "\033[33m"
    CYAN = "\033[36m"
    MAGENTA = "\033[35m"
    DIM = "\033[2m"

    def format(self, record: logging.LogRecord) -> str:
        rendered = super().format(record)
        icon, color = self._style_for(record)
        return f"{color}{icon} {rendered}{self.RESET}"

    def _style_for(self, record: logging.LogRecord) -> tuple[str, str]:
        message = record.getMessage()
        if record.levelno >= logging.ERROR or message.startswith("FAIL"):
            return "✗", self.RED
        if record.levelno >= logging.WARNING:
            return "!", self.YELLOW
        if message.startswith("DONE"):
            return "✓", self.GREEN
        if message.startswith("START"):
            return "▶", self.CYAN
        if message.startswith("METRIC"):
            return "◆", self.MAGENTA
        return "·", self.DIM


def configure_logging(output_dir: Path, level_name: str) -> tuple[logging.Logger, Path]:
    output_dir.mkdir(parents=True, exist_ok=True)
    log_file = output_dir / "run_market_cycle.log"
    logger = logging.getLogger("limit_lock.market_cycle")
    logger.handlers.clear()
    logger.setLevel(getattr(logging, level_name.upper(), logging.INFO))
    logger.propagate = False

    formatter = logging.Formatter(
        "%(asctime)s %(levelname)s %(threadName)s %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )
    console_formatter = ConsoleLogFormatter(
        "%(asctime)s %(levelname)s %(threadName)s %(message)s",
        datefmt="%H:%M:%S",
    )
    file_handler = logging.FileHandler(log_file, encoding="utf-8")
    file_handler.setFormatter(formatter)
    stream_handler = logging.StreamHandler(sys.stderr)
    stream_handler.setFormatter(console_formatter)

    logger.addHandler(file_handler)
    logger.addHandler(stream_handler)
    return logger, log_file


def iter_trade_date_candidates(start_date: str, end_date: str) -> list[str]:
    start = date.fromisoformat(normalize_trade_date(start_date))
    end = date.fromisoformat(normalize_trade_date(end_date))
    if start > end:
        raise ValueError(f"start date {start} is after end date {end}")
    days = []
    current = start
    while current <= end:
        days.append(current.strftime("%Y-%m-%d"))
        current += timedelta(days=1)
    return days


def is_weekend(trade_date: str) -> bool:
    return date.fromisoformat(trade_date).weekday() >= 5


def has_market_cycle_pool_activity(
    fetcher: EastmoneyMarketDataFetcher,
    trade_date: str,
) -> bool:
    for pool_name in ("limit_up", "limit_down", "failed_limit_up"):
        payload = fetcher.fetch_limit_pool(pool_name, trade_date)
        if extract_pool_rows(payload):
            return True
    return False


def should_skip_trade_date(
    fetcher: EastmoneyMarketDataFetcher,
    trade_date: str,
    skip_non_trading_days: bool,
) -> tuple[bool, str]:
    if not skip_non_trading_days:
        return False, ""
    if is_weekend(trade_date):
        return True, "weekend"
    if not has_market_cycle_pool_activity(fetcher, trade_date):
        return True, "empty_limit_pools"
    return False, ""


def resolve_requested_dates(args: argparse.Namespace) -> list[str]:
    if args.start_date or args.end_date:
        if args.date:
            raise ValueError("--date cannot be used together with --start-date/--end-date")
        if not args.start_date or not args.end_date:
            raise ValueError("--start-date and --end-date must be provided together")
        return iter_trade_date_candidates(args.start_date, args.end_date)
    return [normalize_trade_date(args.date)]


def run_one_date(
    trade_date: str,
    args: argparse.Namespace,
    fetcher: EastmoneyMarketDataFetcher,
) -> dict[str, object]:
    output_dir = market_cycle_output_dir(args.output_root, trade_date)
    logger, log_file = configure_logging(output_dir, args.log_level)
    output = DailyMarketCycleJob(
        fetcher=fetcher,
        logger=logger,
        max_workers=args.max_workers,
        refresh_market_snapshot=args.refresh_market_snapshot,
    ).run(
        trade_date=trade_date,
        output_root=args.output_root,
        log_file=str(log_file),
    )
    print(json.dumps(output["manifest"], ensure_ascii=False, indent=2))
    print(json.dumps(output["result"], ensure_ascii=False, indent=2))
    return output


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--date", default=None, help="Trade date, YYYY-MM-DD or YYYYMMDD")
    parser.add_argument("--start-date", default=None, help="Start trade date for batch run")
    parser.add_argument("--end-date", default=None, help="End trade date for batch run")
    parser.add_argument("--output-root", default="outputs")
    parser.add_argument("--max-workers", type=int, default=4, help="Parallel data collection workers")
    parser.add_argument("--log-level", default="INFO", help="Logging level: DEBUG, INFO, WARNING, ERROR")
    parser.add_argument(
        "--refresh-market-snapshot",
        action="store_true",
        help="Ignore existing market_breadth_snapshot.csv and fetch the full-market snapshot again",
    )
    parser.add_argument(
        "--no-skip-non-trading-days",
        action="store_true",
        help="Run requested dates without weekend/empty-pool trading-day checks",
    )
    args = parser.parse_args()

    try:
        trade_dates = resolve_requested_dates(args)
    except ValueError as error:
        parser.error(str(error))

    fetcher = EastmoneyMarketDataFetcher()
    skip_non_trading_days = not args.no_skip_non_trading_days
    batch_summary = []
    for trade_date in trade_dates:
        skip, reason = should_skip_trade_date(fetcher, trade_date, skip_non_trading_days)
        if skip:
            item = {"trade_date": trade_date, "status": "skipped", "reason": reason}
            batch_summary.append(item)
            print(json.dumps(item, ensure_ascii=False))
            continue
        output = run_one_date(trade_date, args, fetcher)
        batch_summary.append(
            {
                "trade_date": trade_date,
                "status": "ran",
                "output_dir": output["manifest"]["output_dir"],
                "regime": output["result"].get("regime"),
                "allow_trade": output["result"].get("allow_trade"),
            }
        )

    if len(trade_dates) > 1:
        print(json.dumps({"batch_summary": batch_summary}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
