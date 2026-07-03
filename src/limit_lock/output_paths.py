"""Centralized dated output paths for the limit-lock workflow."""

from __future__ import annotations

from pathlib import Path


MARKET_CYCLE_DIR = "1_market_cycle"
THEME_SELECTION_DIR = "2_theme_selection"
THS_CONCEPT_BOARD_DIR = "2_ths_concept_boards"
INTRADAY_CANDIDATES_DIR = "3_intraday_candidates"
STOCK_KLINE_ANALYSIS_DIR = "3_1_stock_kline_analysis"
CANDIDATE_VALIDATION_DIR = "4_candidate_validation"
KLINE_CACHE_DIR = "kline_cache"


def compact_trade_date(trade_date: str) -> str:
    return str(trade_date).replace("-", "")


def date_output_dir(output_root: str | Path, trade_date: str) -> Path:
    return Path(output_root) / compact_trade_date(trade_date)


def module_output_dir(output_root: str | Path, trade_date: str, module_dir: str) -> Path:
    return date_output_dir(output_root, trade_date) / module_dir


def market_cycle_output_dir(output_root: str | Path, trade_date: str) -> Path:
    return module_output_dir(output_root, trade_date, MARKET_CYCLE_DIR)


def theme_selection_output_dir(output_root: str | Path, trade_date: str) -> Path:
    return module_output_dir(output_root, trade_date, THEME_SELECTION_DIR)


def ths_concept_board_output_dir(output_root: str | Path, trade_date: str) -> Path:
    return module_output_dir(output_root, trade_date, THS_CONCEPT_BOARD_DIR)


def intraday_candidates_output_dir(output_root: str | Path, trade_date: str) -> Path:
    return module_output_dir(output_root, trade_date, INTRADAY_CANDIDATES_DIR)


def stock_kline_analysis_output_dir(output_root: str | Path, trade_date: str) -> Path:
    return module_output_dir(output_root, trade_date, STOCK_KLINE_ANALYSIS_DIR)


def candidate_validation_output_dir(output_root: str | Path, trade_date: str) -> Path:
    return module_output_dir(output_root, trade_date, CANDIDATE_VALIDATION_DIR)


def kline_cache_output_dir(output_root: str | Path, trade_date: str) -> Path:
    return date_output_dir(output_root, trade_date) / KLINE_CACHE_DIR
