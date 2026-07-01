#!/usr/bin/env python3
"""Collect data and run the daily market cycle analyzer."""

from __future__ import annotations

import argparse
import json
import logging
from pathlib import Path
import sys

from limit_lock.market_cycle_job import DailyMarketCycleJob, normalize_trade_date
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


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--date", default=None, help="Trade date, YYYY-MM-DD or YYYYMMDD")
    parser.add_argument("--output-root", default="outputs")
    parser.add_argument("--max-workers", type=int, default=4, help="Parallel data collection workers")
    parser.add_argument("--log-level", default="INFO", help="Logging level: DEBUG, INFO, WARNING, ERROR")
    parser.add_argument(
        "--refresh-market-snapshot",
        action="store_true",
        help="Ignore existing market_breadth_snapshot.csv and fetch the full-market snapshot again",
    )
    args = parser.parse_args()

    trade_date = normalize_trade_date(args.date)
    output_dir = market_cycle_output_dir(args.output_root, trade_date)
    logger, log_file = configure_logging(output_dir, args.log_level)
    output = DailyMarketCycleJob(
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


if __name__ == "__main__":
    main()
