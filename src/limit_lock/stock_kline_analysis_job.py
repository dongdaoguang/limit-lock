"""File-based execution for the stock K-line analysis module."""

from __future__ import annotations

import csv
import logging
import time
from dataclasses import asdict
from pathlib import Path
from typing import Any

from .market_cycle_job import normalize_trade_date, write_csv, write_json
from .output_paths import stock_kline_analysis_output_dir
from .stock_kline_analysis import (
    StockKlineAnalysisAnalyzer,
    StockKlineAnalysisInput,
    StockKlineAnalysisBatchResult,
    normalize_code,
)


STOCK_KLINE_ANALYSIS_CSV_FIELDS = [
    "trade_date",
    "code",
    "name",
    "kline_model_version",
    "kline_score",
    "raw_close_limit_probability_pct",
    "close_limit_probability_pct",
    "touch_limit_probability_pct",
    "tradable_board_probability_pct",
    "promotion_probability_pct",
    "probability_cap_pct",
    "probability_cap_reason",
    "cycle_phase",
    "trend_structure",
    "volume_price_state",
    "price_position_state",
    "limit_memory_state",
    "volatility_compression_state",
    "chip_pressure_state",
    "gap_structure_state",
    "trend_efficiency_state",
    "candle_context_state",
    "cycle_phase_score",
    "trend_structure_score",
    "price_position_score",
    "volume_price_score",
    "limit_memory_score",
    "volatility_compression_score",
    "chip_pressure_score",
    "gap_structure_score",
    "trend_efficiency_score",
    "candle_context_score",
    "risk_penalty",
    "return_5d_pct",
    "return_10d_pct",
    "return_20d_pct",
    "return_60d_pct",
    "price_position_120d_pct",
    "drawdown_from_60d_high_pct",
    "amount_ratio_20d",
    "turnover_ratio_20d",
    "atr5_pct",
    "atr20_pct",
    "volatility_ratio_5_20",
    "range_width_20d_pct",
    "range_width_60d_pct",
    "compression_days_20d",
    "breakout_after_compression",
    "overhead_pressure_ratio_60d",
    "overhead_pressure_ratio_120d",
    "nearby_pressure_ratio_5pct",
    "volume_price_pressure_above_pct",
    "gap_open_pct",
    "gap_low_pct",
    "gap_filled",
    "gap_count_5d",
    "trend_efficiency_10d",
    "trend_efficiency_20d",
    "higher_low_count_10d",
    "higher_high_count_10d",
    "three_day_close_position_avg",
    "three_day_upper_shadow_avg",
    "limit_up_count_20d",
    "limit_up_count_60d",
    "failed_limit_count_20d",
    "risk_flags",
    "score_reasons",
]

STOCK_KLINE_DECISION_TRACE_CSV_FIELDS = [
    "trade_date",
    "code",
    "name",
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
    "cycle_phase": {
        "name": "个股周期阶段",
        "meaning": "个股自身处于启动、主升、加速、分歧、衰竭或反抽阶段",
        "max_score": 20,
        "rule": "base_breakout:20；launch_confirm:19；main_rising:18；healthy_divergence:16；acceleration:13；exhaustion:1",
        "inputs": ["cycle_phase", "return_20d_pct", "limit_up_count_20d", "breakout_60d_high"],
    },
    "trend_structure": {
        "name": "趋势结构",
        "meaning": "均线排列、突破状态和中期趋势",
        "max_score": 12,
        "rule": "均线多头:12；突破站上均线:11；均线缠绕转强:9；空头:1",
        "inputs": ["ma_alignment", "ma20_slope_pct", "distance_to_ma20_pct"],
    },
    "price_position": {
        "name": "价格位置",
        "meaning": "价格处于平台突破、主升中段、高位延伸或低位反抽",
        "max_score": 10,
        "rule": "平台突破:10；主升中段:8；低位反抽:4；高位延伸:1",
        "inputs": ["price_position_120d_pct", "drawdown_from_60d_high_pct", "distance_to_ma20_pct"],
    },
    "volume_price": {
        "name": "量价结构",
        "meaning": "成交额和换手是否支持涨停延续",
        "max_score": 15,
        "rule": "温和放量突破:15；健康换手:12；缩量一致:9；爆量分歧:1",
        "inputs": ["amount_ratio_20d", "turnover_ratio_20d", "failed_open_count"],
    },
    "limit_memory": {
        "name": "涨停记忆",
        "meaning": "历史涨停活跃度、炸板频率和次日反馈",
        "max_score": 7,
        "rule": "活跃且反馈好:7；首次启动:6；反馈一般:4；历史负反馈:1",
        "inputs": ["limit_up_count_60d", "failed_limit_count_20d", "historical_next_day_premium_pct"],
    },
    "volatility_compression": {
        "name": "波动压缩突破",
        "meaning": "涨停前是否完成波动收敛并向上突破",
        "max_score": 10,
        "rule": "压缩后突破:10；普通突破:7；高位波动扩张:1",
        "inputs": ["volatility_compression_state", "volatility_ratio_5_20", "compression_days_20d", "breakout_after_compression"],
    },
    "chip_pressure": {
        "name": "上方筹码压力",
        "meaning": "用历史成交额近似估算当前价上方压力",
        "max_score": 10,
        "rule": "压力清除:10；压力较轻:8；压力中性:5；压力重:0-2",
        "inputs": ["chip_pressure_state", "overhead_pressure_ratio_120d", "nearby_pressure_ratio_5pct"],
    },
    "gap_structure": {
        "name": "缺口结构",
        "meaning": "跳空缺口是否代表强一致或高位衰竭",
        "max_score": 5,
        "rule": "缺口突破:5；强缺口不补:4；高位缺口衰竭:0",
        "inputs": ["gap_structure_state", "gap_open_pct", "gap_filled", "gap_count_5d"],
    },
    "trend_efficiency": {
        "name": "趋势效率",
        "meaning": "上涨路径是否顺畅，是否高低点持续抬升",
        "max_score": 8,
        "rule": "高效主升:8；爬升突破:6；震荡上涨:2；不稳定延伸:0",
        "inputs": ["trend_efficiency_state", "trend_efficiency_20d", "higher_low_count_10d", "higher_high_count_10d"],
    },
    "candle_context": {
        "name": "多日K线组合",
        "meaning": "涨停前缩量回踩、反包、连续强收或连续抛压",
        "max_score": 3,
        "rule": "缩量回踩突破/反包:3；强收:2；连续抛压:0",
        "inputs": ["candle_context_state", "three_day_close_position_avg", "three_day_upper_shadow_avg", "pre_breakout_volume_shrink"],
    },
    "risk_penalty": {
        "name": "K线风险扣分",
        "meaning": "高位衰竭、趋势未扭转、爆量诱多、远离均线等风险",
        "max_score": 0,
        "rule": "按风险标签扣分，最低-30",
        "inputs": ["risk_flags"],
    },
}


class DailyStockKlineAnalysisJob:
    """Read K-line CSV rows, score stock cycles, and persist decision artifacts."""

    def __init__(
        self,
        analyzer: StockKlineAnalysisAnalyzer | None = None,
        logger: logging.Logger | None = None,
    ):
        self.analyzer = analyzer or StockKlineAnalysisAnalyzer()
        self.logger = logger or logging.getLogger(__name__)

    def run(
        self,
        trade_date: str | None = None,
        kline_csv: str | Path | None = None,
        output_root: str | Path = "outputs",
        limit_up_csv: str | Path | None = None,
        failed_limit_up_csv: str | Path | None = None,
        previous_feedback_csv: str | Path | None = None,
        log_file: str | None = None,
    ) -> dict[str, Any]:
        started_at = time.monotonic()
        trade_date = normalize_trade_date(trade_date)
        output_root = Path(output_root)
        output_dir = stock_kline_analysis_output_dir(output_root, trade_date)
        output_dir.mkdir(parents=True, exist_ok=True)

        if kline_csv is None:
            raise ValueError("kline_csv is required for stock K-line analysis.")

        self.logger.info("START stock_kline_analysis_job trade_date=%s output_dir=%s", trade_date, output_dir)
        analysis_input = self._run_logged_step(
            "load_stock_kline_analysis_input",
            lambda: load_stock_kline_analysis_input(
                trade_date,
                Path(kline_csv),
                Path(limit_up_csv) if limit_up_csv else None,
                Path(failed_limit_up_csv) if failed_limit_up_csv else None,
                Path(previous_feedback_csv) if previous_feedback_csv else None,
            ),
        )
        result = self._run_logged_step("analyze_stock_klines", lambda: self.analyzer.analyze(analysis_input, trade_date))
        self.logger.info(
            "METRIC stock_kline_analysis_result score=%s status=%s rows=%s",
            result.score,
            result.status,
            len(result.analyses),
        )

        input_path = output_dir / "input.json"
        result_path = output_dir / "result.json"
        analysis_csv_path = self._run_logged_step(
            "write_stock_kline_analysis_csv",
            lambda: save_stock_kline_analysis_csv(output_dir, result),
        )
        decision_trace_path = self._run_logged_step(
            "write_stock_kline_analysis_decision_trace_csv",
            lambda: save_stock_kline_decision_trace_csv(output_dir, result),
        )
        self._run_logged_step("write_input_json", lambda: write_json(input_path, {"inputs": [asdict(item) for item in analysis_input]}))
        self._run_logged_step("write_result_json", lambda: write_json(result_path, result.to_dict()))

        manifest = {
            "trade_date": trade_date,
            "output_dir": str(output_dir),
            "input_file": str(input_path),
            "result_file": str(result_path),
            "csv_files": {
                "stock_kline_analysis": analysis_csv_path,
                "stock_kline_analysis_decision_trace": decision_trace_path,
            },
            "source_files": {
                "kline_csv": str(kline_csv),
                "limit_up_csv": str(limit_up_csv) if limit_up_csv else None,
                "failed_limit_up_csv": str(failed_limit_up_csv) if failed_limit_up_csv else None,
                "previous_feedback_csv": str(previous_feedback_csv) if previous_feedback_csv else None,
            },
        }
        if log_file:
            manifest["log_file"] = log_file
        self._run_logged_step("write_manifest_json", lambda: write_json(output_dir / "manifest.json", manifest))
        self.logger.info(
            "DONE stock_kline_analysis_job duration=%.2fs trade_date=%s output_dir=%s",
            time.monotonic() - started_at,
            trade_date,
            output_dir,
        )
        return {
            "manifest": manifest,
            "input": [asdict(item) for item in analysis_input],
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


def load_stock_kline_analysis_input(
    trade_date: str,
    kline_csv: Path,
    limit_up_csv: Path | None = None,
    failed_limit_up_csv: Path | None = None,
    previous_feedback_csv: Path | None = None,
) -> list[StockKlineAnalysisInput]:
    kline_rows = read_csv_required(kline_csv)
    grouped: dict[str, list[dict[str, Any]]] = {}
    names: dict[str, str] = {}
    for row in kline_rows:
        code = normalize_code(row.get("code") or row.get("ts_code") or row.get("symbol"))
        if not code:
            continue
        grouped.setdefault(code, []).append(row)
        if row.get("name"):
            names[code] = str(row.get("name"))

    limit_rows = read_csv_optional(limit_up_csv) if limit_up_csv else []
    failed_rows = read_csv_optional(failed_limit_up_csv) if failed_limit_up_csv else []
    feedback_rows = read_csv_optional(previous_feedback_csv) if previous_feedback_csv else []
    current_limit_by_code = {row_code(row): row for row in limit_rows if row_code(row)}
    failed_by_code = group_by_code(failed_rows)
    feedback_by_code = group_feedback_by_code(feedback_rows)

    inputs = []
    for code, rows in sorted(grouped.items()):
        current_limit = current_limit_by_code.get(code, {})
        name = names.get(code) or str(current_limit.get("name") or current_limit.get("current_name") or code)
        inputs.append(
            StockKlineAnalysisInput(
                trade_date=trade_date,
                code=code,
                name=name,
                kline_rows=rows,
                current_limit_row=current_limit,
                historical_limit_rows=failed_by_code.get(code, []),
                previous_feedback_rows=feedback_by_code.get(code, []),
                metadata={"source": "kline_csv"},
            )
        )
    return inputs


def save_stock_kline_analysis_csv(output_dir: Path, result: StockKlineAnalysisBatchResult) -> str:
    path = output_dir / "stock_kline_analysis.csv"
    rows = build_stock_kline_analysis_rows(result)
    write_csv(path, rows, STOCK_KLINE_ANALYSIS_CSV_FIELDS)
    return str(path)


def save_stock_kline_decision_trace_csv(output_dir: Path, result: StockKlineAnalysisBatchResult) -> str:
    path = output_dir / "stock_kline_analysis_decision_trace.csv"
    rows = build_stock_kline_decision_trace_rows(result)
    write_csv(path, rows, STOCK_KLINE_DECISION_TRACE_CSV_FIELDS)
    return str(path)


def build_stock_kline_analysis_rows(result: StockKlineAnalysisBatchResult) -> list[dict[str, Any]]:
    rows = []
    for item in result.analyses:
        components = item.get("component_scores", {})
        metrics = item.get("metrics", {})
        factor_states = item.get("factor_states", {})
        probabilities = item.get("probability_estimates", {})
        caps = item.get("probability_caps", {})
        rows.append(
            {
                "trade_date": item.get("trade_date"),
                "code": item.get("code"),
                "name": item.get("name"),
                "kline_model_version": item.get("kline_model_version"),
                "kline_score": item.get("kline_score"),
                "raw_close_limit_probability_pct": probabilities.get("raw_close_limit_probability_pct"),
                "close_limit_probability_pct": probabilities.get("close_limit_probability_pct"),
                "touch_limit_probability_pct": probabilities.get("touch_limit_probability_pct"),
                "tradable_board_probability_pct": probabilities.get("tradable_board_probability_pct"),
                "promotion_probability_pct": probabilities.get("promotion_probability_pct"),
                "probability_cap_pct": caps.get("close_limit_probability_cap_pct"),
                "probability_cap_reason": caps.get("reason"),
                "cycle_phase": item.get("cycle_phase"),
                "trend_structure": item.get("trend_structure"),
                "volume_price_state": item.get("volume_price_state"),
                "price_position_state": item.get("price_position_state"),
                "limit_memory_state": item.get("limit_memory_state"),
                "volatility_compression_state": factor_states.get("volatility_compression"),
                "chip_pressure_state": factor_states.get("chip_pressure"),
                "gap_structure_state": factor_states.get("gap_structure"),
                "trend_efficiency_state": factor_states.get("trend_efficiency"),
                "candle_context_state": factor_states.get("candle_context"),
                "cycle_phase_score": components.get("cycle_phase"),
                "trend_structure_score": components.get("trend_structure"),
                "price_position_score": components.get("price_position"),
                "volume_price_score": components.get("volume_price"),
                "limit_memory_score": components.get("limit_memory"),
                "volatility_compression_score": components.get("volatility_compression"),
                "chip_pressure_score": components.get("chip_pressure"),
                "gap_structure_score": components.get("gap_structure"),
                "trend_efficiency_score": components.get("trend_efficiency"),
                "candle_context_score": components.get("candle_context"),
                "risk_penalty": components.get("risk_penalty"),
                "return_5d_pct": metrics.get("return_5d_pct"),
                "return_10d_pct": metrics.get("return_10d_pct"),
                "return_20d_pct": metrics.get("return_20d_pct"),
                "return_60d_pct": metrics.get("return_60d_pct"),
                "price_position_120d_pct": metrics.get("price_position_120d_pct"),
                "drawdown_from_60d_high_pct": metrics.get("drawdown_from_60d_high_pct"),
                "amount_ratio_20d": metrics.get("amount_ratio_20d"),
                "turnover_ratio_20d": metrics.get("turnover_ratio_20d"),
                "atr5_pct": metrics.get("atr5_pct"),
                "atr20_pct": metrics.get("atr20_pct"),
                "volatility_ratio_5_20": metrics.get("volatility_ratio_5_20"),
                "range_width_20d_pct": metrics.get("range_width_20d_pct"),
                "range_width_60d_pct": metrics.get("range_width_60d_pct"),
                "compression_days_20d": metrics.get("compression_days_20d"),
                "breakout_after_compression": metrics.get("breakout_after_compression"),
                "overhead_pressure_ratio_60d": metrics.get("overhead_pressure_ratio_60d"),
                "overhead_pressure_ratio_120d": metrics.get("overhead_pressure_ratio_120d"),
                "nearby_pressure_ratio_5pct": metrics.get("nearby_pressure_ratio_5pct"),
                "volume_price_pressure_above_pct": metrics.get("volume_price_pressure_above_pct"),
                "gap_open_pct": metrics.get("gap_open_pct"),
                "gap_low_pct": metrics.get("gap_low_pct"),
                "gap_filled": metrics.get("gap_filled"),
                "gap_count_5d": metrics.get("gap_count_5d"),
                "trend_efficiency_10d": metrics.get("trend_efficiency_10d"),
                "trend_efficiency_20d": metrics.get("trend_efficiency_20d"),
                "higher_low_count_10d": metrics.get("higher_low_count_10d"),
                "higher_high_count_10d": metrics.get("higher_high_count_10d"),
                "three_day_close_position_avg": metrics.get("three_day_close_position_avg"),
                "three_day_upper_shadow_avg": metrics.get("three_day_upper_shadow_avg"),
                "limit_up_count_20d": metrics.get("limit_up_count_20d"),
                "limit_up_count_60d": metrics.get("limit_up_count_60d"),
                "failed_limit_count_20d": metrics.get("failed_limit_count_20d"),
                "risk_flags": join_list(item.get("risk_flags", [])),
                "score_reasons": format_reason_map(item.get("score_reasons", {})),
            }
        )
    return rows


def build_stock_kline_decision_trace_rows(result: StockKlineAnalysisBatchResult) -> list[dict[str, Any]]:
    rows = []
    for item in result.analyses:
        metrics = item.get("metrics", {})
        components = item.get("component_scores", {})
        reasons = item.get("score_reasons", {})
        factor_states = item.get("factor_states", {})
        probabilities = item.get("probability_estimates", {})
        caps = item.get("probability_caps", {})
        enriched_metrics = {
            **metrics,
            **{f"{key}_state": value for key, value in factor_states.items()},
            "cycle_phase": item.get("cycle_phase"),
            "risk_flags": join_list(item.get("risk_flags", [])),
        }
        for indicator, definition in COMPONENT_DEFINITIONS.items():
            rows.append(
                {
                    "trade_date": item.get("trade_date"),
                    "code": item.get("code"),
                    "name": item.get("name"),
                    "row_type": "component" if indicator != "risk_penalty" else "risk",
                    "indicator": indicator,
                    "indicator_name": definition["name"],
                    "meaning": definition["meaning"],
                    "input_value": format_metric_inputs(enriched_metrics, definition["inputs"]),
                    "score": components.get(indicator),
                    "max_score": definition["max_score"],
                    "scoring_rule": definition["rule"],
                    "decision_reason": reasons.get(indicator),
                    "result_value": item.get("kline_score"),
                }
            )
        rows.append(
            {
                "trade_date": item.get("trade_date"),
                "code": item.get("code"),
                "name": item.get("name"),
                "row_type": "decision",
                "indicator": "kline_score",
                "indicator_name": "K线总分",
                "meaning": "个股自身周期、趋势、位置、量价、记忆和风险后的综合得分",
                "input_value": (
                    f"cycle_phase={item.get('cycle_phase')}; "
                    f"close_limit_probability_pct={probabilities.get('close_limit_probability_pct')}; "
                    f"probability_cap_pct={caps.get('close_limit_probability_cap_pct')}; "
                    f"risk_flags={join_list(item.get('risk_flags', []))}"
                ),
                "score": item.get("kline_score"),
                "max_score": 100,
                "scoring_rule": "V2分项加总后限制在0-100区间，并用风险硬上限约束封板概率",
                "decision_reason": f"kline_score={item.get('kline_score')}",
                "result_value": item.get("kline_score"),
            }
        )
    return rows


def read_csv_required(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        raise FileNotFoundError(f"required CSV not found: {path}")
    return read_csv_optional(path)


def read_csv_optional(path: Path | None) -> list[dict[str, Any]]:
    if path is None or not path.exists():
        return []
    with path.open("r", encoding="utf-8-sig", newline="") as file:
        return list(csv.DictReader(file))


def row_code(row: dict[str, Any]) -> str:
    return normalize_code(row.get("code") or row.get("current_code") or row.get("ts_code") or row.get("symbol"))


def group_by_code(rows: list[dict[str, Any]]) -> dict[str, list[dict[str, Any]]]:
    grouped: dict[str, list[dict[str, Any]]] = {}
    for row in rows:
        code = row_code(row)
        if code:
            grouped.setdefault(code, []).append(row)
    return grouped


def group_feedback_by_code(rows: list[dict[str, Any]]) -> dict[str, list[dict[str, Any]]]:
    grouped: dict[str, list[dict[str, Any]]] = {}
    for row in rows:
        code = normalize_code(row.get("code") or row.get("current_code"))
        if code:
            grouped.setdefault(code, []).append(row)
    return grouped


def format_metric_inputs(metrics: dict[str, Any], keys: list[str]) -> str:
    return "; ".join(f"{key}={metrics.get(key)}" for key in keys)


def join_list(values: list[Any]) -> str:
    return "、".join(str(value) for value in values if value not in (None, ""))


def format_reason_map(values: dict[str, str]) -> str:
    return "；".join(f"{key}:{value}" for key, value in values.items())
