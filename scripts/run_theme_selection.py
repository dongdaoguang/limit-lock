#!/usr/bin/env python3
"""Run the daily theme selection analyzer from market-cycle CSV packages."""

from __future__ import annotations

import argparse
import json
import logging
from pathlib import Path
import sys

from limit_lock.market_cycle_job import normalize_trade_date
from limit_lock.output_paths import theme_selection_output_dir
from limit_lock.theme_selection_job import DailyThemeSelectionJob


def configure_logging(output_dir: Path, level_name: str) -> tuple[logging.Logger, Path]:
    output_dir.mkdir(parents=True, exist_ok=True)
    log_file = output_dir / "run_theme_selection.log"
    logger = logging.getLogger("limit_lock.theme_selection")
    logger.handlers.clear()
    logger.setLevel(getattr(logging, level_name.upper(), logging.INFO))
    logger.propagate = False

    formatter = logging.Formatter(
        "%(asctime)s %(levelname)s %(threadName)s %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )
    console_formatter = logging.Formatter(
        "%(asctime)s %(levelname)s %(message)s",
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
    parser.add_argument("--log-level", default="INFO", help="Logging level: DEBUG, INFO, WARNING, ERROR")
    args = parser.parse_args()

    trade_date = normalize_trade_date(args.date)
    output_dir = theme_selection_output_dir(args.output_root, trade_date)
    logger, log_file = configure_logging(output_dir, args.log_level)
    output = DailyThemeSelectionJob(logger=logger).run(
        trade_date=trade_date,
        output_root=args.output_root,
        log_file=str(log_file),
    )
    print(json.dumps(output["manifest"], ensure_ascii=False, indent=2))
    print(json.dumps(output["result"], ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
