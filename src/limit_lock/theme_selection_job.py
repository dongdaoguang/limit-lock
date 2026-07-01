"""Daily file-based execution for the theme selection module."""

from __future__ import annotations

import csv
import logging
import time
from dataclasses import asdict
from pathlib import Path
from typing import Any

from .market_cycle_job import normalize_trade_date, write_csv, write_json
from .output_paths import market_cycle_output_dir, theme_selection_output_dir
from .theme_selection import ThemeSelectionAnalyzer, ThemeSelectionInput, ThemeSelectionResult


THEME_CANDIDATES_CSV_FIELDS = [
    "trade_date",
    "rank",
    "theme_name",
    "status",
    "score",
    "heat_score",
    "leadership_score",
    "limit_quality_score",
    "continuity_score",
    "capacity_score",
    "consensus_score",
    "limit_up_count",
    "first_board_count",
    "second_board_count",
    "high_board_count",
    "max_consecutive_boards",
    "earliest_first_limit_time",
    "front_row_count",
    "late_board_count",
    "failed_pool_count",
    "limit_down_count",
    "total_seal_amount_yuan",
    "total_amount_yuan",
    "median_amount_yuan",
    "median_float_market_cap_yuan",
    "seal_amount_to_float_mcap",
    "previous_sample_count",
    "theme_promoted_count",
    "theme_promotion_rate_pct",
    "theme_avg_next_day_premium_pct",
    "theme_high_board_negative_count",
    "risk_flags",
    "source_tags",
    "member_codes",
    "member_names",
]

THEME_SELECTION_DECISION_TRACE_CSV_FIELDS = [
    "trade_date",
    "theme_rank",
    "theme_name",
    "row_type",
    "indicator",
    "indicator_name",
    "meaning",
    "input_value",
    "score",
    "max_score",
    "scoring_rule",
    "decision_reason",
    "result_value",
]

COMPONENT_DEFINITIONS = {
    "heat": {
        "name": "热度扩散",
        "meaning": "题材内涨停数量和扩散强度",
        "max_score": 25,
        "rule": ">=8:25；5-7:20；3-4:15；2:8；1:3",
        "inputs": ["limit_up_count"],
    },
    "leadership": {
        "name": "前排梯队",
        "meaning": "最早封板、连板高度和梯队完整度",
        "max_score": 20,
        "rule": "3板+且前排充足:20；2板+且有首板:16；首板前排:12；后排为主:6",
        "inputs": [
            "max_consecutive_boards",
            "front_row_count",
            "first_board_count",
            "late_board_ratio",
        ],
    },
    "limit_quality": {
        "name": "封板质量",
        "meaning": "封单金额、开板次数和同题材炸板压力",
        "max_score": 15,
        "rule": "开板少且封单强:15；质量较好:12；有分歧回封:8；开板偏多:4；炸板样本扣分",
        "inputs": [
            "avg_failed_open_count",
            "seal_amount_to_float_mcap",
            "failed_pool_count",
        ],
    },
    "continuity": {
        "name": "持续反馈",
        "meaning": "昨日同题材涨停股今日晋级率、平均溢价和高位负反馈",
        "max_score": 20,
        "rule": "晋级率>=40且平均溢价>=3:20；晋级率>=25或溢价为正:15；反馈偏弱:10/5；高位负反馈:1",
        "inputs": [
            "previous_sample_count",
            "theme_promotion_rate_pct",
            "theme_avg_next_day_premium_pct",
            "theme_high_board_negative_count",
        ],
    },
    "capacity": {
        "name": "容量流动性",
        "meaning": "题材内成交额、流通市值和资金容量",
        "max_score": 10,
        "rule": "总成交>=200亿或中位成交>=10亿:10；>=80亿或>=5亿:8；>=20亿:5；否则2",
        "inputs": [
            "total_amount_yuan",
            "median_amount_yuan",
            "median_float_market_cap_yuan",
        ],
    },
    "consensus": {
        "name": "题材一致性",
        "meaning": "题材标签、概念归属和行业聚合是否互相印证",
        "max_score": 10,
        "rule": "第一版仅行业fallback，按中性偏保守5分",
        "inputs": ["consensus_source"],
    },
}


class DailyThemeSelectionJob:
    """Read market-cycle CSV packages, rank themes, and persist decision artifacts."""

    def __init__(
        self,
        analyzer: ThemeSelectionAnalyzer | None = None,
        logger: logging.Logger | None = None,
    ):
        self.analyzer = analyzer or ThemeSelectionAnalyzer()
        self.logger = logger or logging.getLogger(__name__)

    def run(
        self,
        trade_date: str | None = None,
        output_root: str | Path = "outputs",
        log_file: str | None = None,
    ) -> dict[str, Any]:
        started_at = time.monotonic()
        trade_date = normalize_trade_date(trade_date)
        output_root = Path(output_root)
        output_dir = theme_selection_output_dir(output_root, trade_date)
        output_dir.mkdir(parents=True, exist_ok=True)

        self.logger.info("START theme_selection_job trade_date=%s output_dir=%s", trade_date, output_dir)
        theme_input = self._run_logged_step(
            "load_theme_selection_input",
            lambda: load_theme_selection_input(output_root, trade_date),
        )
        result = self._run_logged_step(
            "analyze_theme_selection",
            lambda: self.analyzer.analyze(theme_input),
        )
        self.logger.info(
            "METRIC theme_selection_result score=%s status=%s selected=%s watch=%s",
            result.score,
            result.status,
            len(result.selected_themes),
            len(result.watch_themes),
        )

        input_path = output_dir / "input.json"
        result_path = output_dir / "result.json"
        candidates_path = self._run_logged_step(
            "write_theme_candidates_csv",
            lambda: save_theme_candidates_csv(output_dir, result),
        )
        decision_trace_path = self._run_logged_step(
            "write_theme_selection_decision_trace_csv",
            lambda: save_theme_selection_decision_trace_csv(output_dir, result),
        )
        self._run_logged_step("write_input_json", lambda: write_json(input_path, asdict(theme_input)))
        self._run_logged_step("write_result_json", lambda: write_json(result_path, result.to_dict()))

        manifest = {
            "trade_date": trade_date,
            "output_dir": str(output_dir),
            "input_file": str(input_path),
            "result_file": str(result_path),
            "csv_files": {
                "theme_candidates": candidates_path,
                "theme_selection_decision_trace": decision_trace_path,
            },
            "source_files": theme_input.metadata.get("source_files", {}),
        }
        if log_file:
            manifest["log_file"] = log_file
        self._run_logged_step("write_manifest_json", lambda: write_json(output_dir / "manifest.json", manifest))
        self.logger.info(
            "DONE theme_selection_job duration=%.2fs trade_date=%s output_dir=%s",
            time.monotonic() - started_at,
            trade_date,
            output_dir,
        )
        return {
            "manifest": manifest,
            "input": asdict(theme_input),
            "result": result.to_dict(),
        }

    def _run_logged_step(self, step_name: str, action):
        started_at = time.monotonic()
        self.logger.info("START %s", step_name)
        try:
            result = action()
        except Exception:
            self.logger.exception("FAIL %s duration=%.2fs", step_name, time.monotonic() - started_at)
            raise
        self.logger.info("DONE %s duration=%.2fs", step_name, time.monotonic() - started_at)
        return result


def load_theme_selection_input(output_root: str | Path, trade_date: str) -> ThemeSelectionInput:
    output_root = Path(output_root)
    market_cycle_dir = market_cycle_output_dir(output_root, trade_date)
    result_path = market_cycle_dir / "result.json"
    if not result_path.exists():
        raise FileNotFoundError(
            f"market cycle result not found: {result_path}. Run MarketCycle before ThemeSelection."
        )

    market_cycle_result = read_json(result_path)
    market_context = market_cycle_result.get("next_context") or {}
    source_files = {
        "market_cycle_result": str(result_path),
        "limit_up_pool": str(market_cycle_dir / "limit_up_pool.csv"),
        "previous_limit_feedback": str(market_cycle_dir / "previous_limit_feedback.csv"),
        "failed_limit_up_pool": str(market_cycle_dir / "failed_limit_up_pool.csv"),
        "limit_down_pool": str(market_cycle_dir / "limit_down_pool.csv"),
        "limit_down_detected_from_snapshot": str(
            market_cycle_dir / "limit_down_detected_from_snapshot.csv"
        ),
        "market_breadth_snapshot": str(market_cycle_dir / "market_breadth_snapshot.csv"),
    }

    limit_up_rows = read_csv_required(Path(source_files["limit_up_pool"]))
    return ThemeSelectionInput(
        trade_date=trade_date,
        market_context=market_context,
        limit_up_rows=limit_up_rows,
        previous_feedback_rows=read_csv_optional(Path(source_files["previous_limit_feedback"])),
        failed_limit_up_rows=read_csv_optional(Path(source_files["failed_limit_up_pool"])),
        limit_down_rows=read_csv_optional(Path(source_files["limit_down_pool"])),
        limit_down_detected_rows=read_csv_optional(Path(source_files["limit_down_detected_from_snapshot"])),
        market_breadth_rows=read_csv_optional(Path(source_files["market_breadth_snapshot"])),
        metadata={
            "source": "market_cycle_csv_packages",
            "source_files": source_files,
            "limit_up_rows": len(limit_up_rows),
        },
    )


def save_theme_candidates_csv(output_dir: Path, result: ThemeSelectionResult) -> str:
    path = output_dir / "theme_candidates.csv"
    rows = build_theme_candidate_rows(result)
    write_csv(path, rows, THEME_CANDIDATES_CSV_FIELDS)
    return str(path)


def save_theme_selection_decision_trace_csv(output_dir: Path, result: ThemeSelectionResult) -> str:
    path = output_dir / "theme_selection_decision_trace.csv"
    rows = build_theme_selection_decision_trace_rows(result)
    write_csv(path, rows, THEME_SELECTION_DECISION_TRACE_CSV_FIELDS)
    return str(path)


def build_theme_candidate_rows(result: ThemeSelectionResult) -> list[dict[str, Any]]:
    themes = result.signals.get("themes", []) if result.signals else []
    rows = []
    for theme in themes:
        metrics = theme.get("metrics", {})
        components = theme.get("component_scores", {})
        rows.append(
            {
                "trade_date": result.trade_date,
                "rank": theme.get("rank"),
                "theme_name": theme.get("theme_name"),
                "status": theme.get("status"),
                "score": theme.get("score"),
                "heat_score": components.get("heat"),
                "leadership_score": components.get("leadership"),
                "limit_quality_score": components.get("limit_quality"),
                "continuity_score": components.get("continuity"),
                "capacity_score": components.get("capacity"),
                "consensus_score": components.get("consensus"),
                "limit_up_count": metrics.get("limit_up_count"),
                "first_board_count": metrics.get("first_board_count"),
                "second_board_count": metrics.get("second_board_count"),
                "high_board_count": metrics.get("high_board_count"),
                "max_consecutive_boards": metrics.get("max_consecutive_boards"),
                "earliest_first_limit_time": metrics.get("earliest_first_limit_time"),
                "front_row_count": metrics.get("front_row_count"),
                "late_board_count": metrics.get("late_board_count"),
                "failed_pool_count": metrics.get("failed_pool_count"),
                "limit_down_count": metrics.get("limit_down_count"),
                "total_seal_amount_yuan": metrics.get("total_seal_amount_yuan"),
                "total_amount_yuan": metrics.get("total_amount_yuan"),
                "median_amount_yuan": metrics.get("median_amount_yuan"),
                "median_float_market_cap_yuan": metrics.get("median_float_market_cap_yuan"),
                "seal_amount_to_float_mcap": metrics.get("seal_amount_to_float_mcap"),
                "previous_sample_count": metrics.get("previous_sample_count"),
                "theme_promoted_count": metrics.get("theme_promoted_count"),
                "theme_promotion_rate_pct": metrics.get("theme_promotion_rate_pct"),
                "theme_avg_next_day_premium_pct": metrics.get("theme_avg_next_day_premium_pct"),
                "theme_high_board_negative_count": metrics.get("theme_high_board_negative_count"),
                "risk_flags": join_list(theme.get("risk_flags", [])),
                "source_tags": join_list(theme.get("source_tags", [])),
                "member_codes": join_list(theme.get("member_codes", [])),
                "member_names": join_list(theme.get("member_names", [])),
            }
        )
    return rows


def build_theme_selection_decision_trace_rows(
    result: ThemeSelectionResult,
) -> list[dict[str, Any]]:
    themes = result.signals.get("themes", []) if result.signals else []
    rows = []
    for theme in themes:
        metrics = theme.get("metrics", {})
        components = theme.get("component_scores", {})
        reasons = theme.get("score_reasons", {})
        for indicator, definition in COMPONENT_DEFINITIONS.items():
            rows.append(
                {
                    "trade_date": result.trade_date,
                    "theme_rank": theme.get("rank"),
                    "theme_name": theme.get("theme_name"),
                    "row_type": "component",
                    "indicator": indicator,
                    "indicator_name": definition["name"],
                    "meaning": definition["meaning"],
                    "input_value": format_metric_inputs(metrics, definition["inputs"]),
                    "score": components.get(indicator),
                    "max_score": definition["max_score"],
                    "scoring_rule": definition["rule"],
                    "decision_reason": reasons.get(indicator),
                    "result_value": theme.get("score"),
                }
            )
        rows.append(
            {
                "trade_date": result.trade_date,
                "theme_rank": theme.get("rank"),
                "theme_name": theme.get("theme_name"),
                "row_type": "decision",
                "indicator": "theme_status",
                "indicator_name": "题材状态",
                "meaning": "结合总分、周期阈值和风险标记后的题材入选状态",
                "input_value": f"score={theme.get('score')}; risk_flags={join_list(theme.get('risk_flags', []))}",
                "score": theme.get("score"),
                "max_score": 100,
                "scoring_rule": "按市场周期动态阈值判定 pass/watch/block，并根据题材风险降级",
                "decision_reason": f"status={theme.get('status')}",
                "result_value": theme.get("status"),
            }
        )
    return rows


def read_csv_required(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        raise FileNotFoundError(f"required CSV not found: {path}")
    return read_csv_optional(path)


def read_csv_optional(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    with path.open("r", encoding="utf-8-sig", newline="") as file:
        return list(csv.DictReader(file))


def read_json(path: Path) -> dict[str, Any]:
    import json

    return json.loads(path.read_text(encoding="utf-8"))


def format_metric_inputs(metrics: dict[str, Any], keys: list[str]) -> str:
    return "; ".join(f"{key}={metrics.get(key)}" for key in keys)


def join_list(values: list[Any]) -> str:
    return "、".join(str(value) for value in values if value not in (None, ""))
