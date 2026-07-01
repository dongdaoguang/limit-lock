"""File-based execution for the intraday candidate stock pool module."""

from __future__ import annotations

import csv
import logging
import os
import subprocess
import sys
import time
from dataclasses import asdict, replace
from pathlib import Path
from typing import Any, Callable

from .intraday_candidates import IntradayCandidatesAnalyzer, IntradayCandidatesInput, IntradayCandidatesResult, normalize_code
from .market_cycle_job import normalize_trade_date, write_csv, write_json
from .output_paths import (
    intraday_candidates_output_dir,
    kline_cache_output_dir,
    market_cycle_output_dir,
    stock_kline_analysis_output_dir,
    theme_selection_output_dir,
)
from .stock_kline_analysis import StockKlineAnalysisAnalyzer
from .stock_kline_analysis_job import (
    load_stock_kline_analysis_input,
    save_stock_kline_analysis_csv,
    save_stock_kline_decision_trace_csv,
)


CANDIDATES_CSV_FIELDS = [
    "trade_date",
    "candidate_rank",
    "candidate_status",
    "code",
    "name",
    "theme_name",
    "theme_rank",
    "theme_status",
    "theme_score",
    "preliminary_score",
    "kline_analysis_available",
    "kline_score",
    "candidate_score",
    "touch_limit_probability",
    "close_limit_probability",
    "promotion_probability",
    "stock_role",
    "stock_stage",
    "kline_cycle_phase",
    "trend_structure",
    "volume_price_state",
    "price_position_state",
    "limit_memory_state",
    "consecutive_boards",
    "first_limit_time",
    "last_limit_time",
    "failed_open_count",
    "seal_amount_yuan",
    "seal_amount_to_float_mcap",
    "turnover_pct",
    "amount_yuan",
    "float_market_cap_yuan",
    "relative_theme_position",
    "market_context_score",
    "theme_context_score",
    "stock_position_score",
    "limit_quality_score",
    "preliminary_risk_penalty",
    "kline_cycle_score",
    "trend_structure_score",
    "volume_price_score",
    "limit_memory_score",
    "kline_risk_penalty",
    "risk_flags",
    "score_reasons",
    "auction_watch_conditions",
]

TOP_RECOMMENDATIONS_CSV_FIELDS = [
    "trade_date",
    "candidate_rank",
    "candidate_status",
    "code",
    "name",
    "theme_name",
    "candidate_score",
    "close_limit_probability",
    "touch_limit_probability",
    "promotion_probability",
    "preliminary_score",
    "kline_score",
    "stock_role",
    "kline_cycle_phase",
]

CANDIDATE_DECISION_TRACE_CSV_FIELDS = [
    "trade_date",
    "candidate_rank",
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
    "market_context": {
        "name": "市场环境",
        "meaning": "市场周期、攻击强度和市场风险",
        "max_score": 20,
        "rule": "主升积极:20；修复:15；混沌:10；退潮/冰点低分；市场风险扣分",
        "inputs": ["market_regime", "attack_level", "market_risk_flags"],
    },
    "theme_context": {
        "name": "题材环境",
        "meaning": "题材排名、状态、强度和题材风险",
        "max_score": 30,
        "rule": "排名第1且高分:30；前三pass:26；pass:22；watch:8-14；block:0",
        "inputs": ["theme_name", "theme_rank", "theme_status", "theme_score"],
    },
    "stock_position": {
        "name": "个股地位",
        "meaning": "题材龙头、前排、晋级候选、中军、后排等角色",
        "max_score": 25,
        "rule": "theme_leader:25；front_runner:20；promotion_candidate:16；back_row:4",
        "inputs": ["stock_role", "relative_theme_position", "consecutive_boards", "first_limit_time"],
    },
    "limit_quality": {
        "name": "封板质量",
        "meaning": "封板时间、开板次数、封单强度、换手和成交额",
        "max_score": 25,
        "rule": "早盘强封高分；分歧回封中分；尾盘/反复开板/封单弱低分",
        "inputs": ["first_limit_time", "failed_open_count", "seal_amount_to_float_mcap", "turnover_pct"],
    },
    "preliminary_risk_penalty": {
        "name": "初筛风险扣分",
        "meaning": "市场阻断、题材负反馈、后排、尾盘、炸板、封单弱等风险",
        "max_score": 0,
        "rule": "风险扣分，最低-20",
        "inputs": ["risk_flags"],
    },
}


class DailyIntradayCandidatesJob:
    """Read upstream module outputs, score candidates, and persist artifacts."""

    def __init__(
        self,
        analyzer: IntradayCandidatesAnalyzer | None = None,
        kline_analyzer: StockKlineAnalysisAnalyzer | None = None,
        kline_cache_fetcher: Callable[[Path, str], None] | None = None,
        logger: logging.Logger | None = None,
    ):
        self.analyzer = analyzer or IntradayCandidatesAnalyzer()
        self.kline_analyzer = kline_analyzer or StockKlineAnalysisAnalyzer()
        self.kline_cache_fetcher = kline_cache_fetcher
        self.logger = logger or logging.getLogger(__name__)

    def run(
        self,
        trade_date: str | None = None,
        output_root: str | Path = "outputs",
        kline_csv: str | Path | None = None,
        log_file: str | None = None,
    ) -> dict[str, Any]:
        started_at = time.monotonic()
        trade_date = normalize_trade_date(trade_date)
        output_root = Path(output_root)
        output_dir = intraday_candidates_output_dir(output_root, trade_date)
        kline_output_dir = stock_kline_analysis_output_dir(output_root, trade_date)
        output_dir.mkdir(parents=True, exist_ok=True)
        kline_output_dir.mkdir(parents=True, exist_ok=True)

        self.logger.info("START intraday_candidates_job trade_date=%s output_dir=%s", trade_date, output_dir)
        base_input = self._run_logged_step(
            "load_intraday_candidates_input",
            lambda: load_intraday_candidates_input(output_root, trade_date),
        )
        preliminary_input = replace(base_input, kline_analysis_by_code={}, use_kline_score=False)
        preliminary_result = self._run_logged_step(
            "analyze_preliminary_intraday_candidates",
            lambda: self.analyzer.analyze(preliminary_input),
        )
        shortlist_codes = self._run_logged_step(
            "select_kline_review_shortlist",
            lambda: select_kline_review_shortlist(preliminary_result),
        )
        kline_csv_path = self._run_logged_step(
            "ensure_candidate_kline_csv",
            lambda: ensure_candidate_kline_csv(
                output_root,
                trade_date,
                kline_csv,
                logger=self.logger,
                fetcher=self.kline_cache_fetcher,
            ),
        )
        kline_result = self._run_logged_step(
            "generate_stock_kline_review_for_shortlist",
            lambda: self.run_stock_kline_review(output_root, trade_date, kline_csv_path, shortlist_codes),
        )
        kline_analysis_csv_path = self._run_logged_step(
            "write_generated_stock_kline_analysis_csv",
            lambda: save_stock_kline_analysis_csv(kline_output_dir, kline_result),
        )
        kline_trace_path = self._run_logged_step(
            "write_generated_stock_kline_analysis_decision_trace_csv",
            lambda: save_stock_kline_decision_trace_csv(kline_output_dir, kline_result),
        )
        kline_input_path = kline_output_dir / "input.json"
        kline_result_path = kline_output_dir / "result.json"
        kline_manifest_path = kline_output_dir / "manifest.json"
        self._run_logged_step(
            "write_generated_stock_kline_input_json",
            lambda: write_json(
                kline_input_path,
                {
                    "trade_date": trade_date,
                    "kline_csv": str(kline_csv_path),
                    "shortlist_codes": shortlist_codes,
                },
            ),
        )
        self._run_logged_step("write_generated_stock_kline_result_json", lambda: write_json(kline_result_path, kline_result.to_dict()))
        generated_kline_manifest = {
            "trade_date": trade_date,
            "output_dir": str(kline_output_dir),
            "input_file": str(kline_input_path),
            "result_file": str(kline_result_path),
            "csv_files": {
                "stock_kline_analysis": kline_analysis_csv_path,
                "stock_kline_analysis_decision_trace": kline_trace_path,
            },
            "source_files": {
                "kline_csv": str(kline_csv_path),
                "limit_up_csv": str(market_cycle_output_dir(output_root, trade_date) / "limit_up_pool.csv"),
                "failed_limit_up_csv": str(market_cycle_output_dir(output_root, trade_date) / "failed_limit_up_pool.csv"),
                "previous_feedback_csv": str(market_cycle_output_dir(output_root, trade_date) / "previous_limit_feedback.csv"),
            },
            "source": "generated_after_preliminary_screen",
            "shortlist_count": len(shortlist_codes),
            "analysis_count": len(kline_result.analysis_by_code),
        }
        self._run_logged_step("write_generated_stock_kline_manifest_json", lambda: write_json(kline_manifest_path, generated_kline_manifest))
        metadata = dict(base_input.metadata)
        source_files = dict(metadata.get("source_files", {}))
        source_files.update(
            {
                "kline_csv": str(kline_csv_path),
                "generated_stock_kline_analysis_result": str(kline_result_path),
                "generated_stock_kline_analysis_csv": kline_analysis_csv_path,
                "generated_stock_kline_analysis_decision_trace": kline_trace_path,
            }
        )
        metadata.update(
            {
                "source_files": source_files,
                "kline_review_source": "generated_after_preliminary_screen",
                "preliminary_candidate_count": len(preliminary_result.candidates),
                "kline_review_shortlist_count": len(shortlist_codes),
                "kline_review_shortlist_codes": shortlist_codes,
                "kline_analysis_count": len(kline_result.analysis_by_code),
            }
        )
        candidate_input = replace(
            base_input,
            kline_analysis_by_code=kline_result.analysis_by_code,
            use_kline_score=True,
            metadata=metadata,
        )
        result = self._run_logged_step(
            "analyze_final_intraday_candidates",
            lambda: self.analyzer.analyze(candidate_input),
        )
        self.logger.info(
            "METRIC intraday_candidates_result score=%s status=%s core=%s watch=%s blocked=%s",
            result.score,
            result.status,
            len(result.core_candidates),
            len(result.watch_candidates),
            len(result.blocked_candidates),
        )

        input_path = output_dir / "input.json"
        result_path = output_dir / "result.json"
        candidates_path = self._run_logged_step(
            "write_candidates_csv",
            lambda: save_candidates_csv(output_dir, result),
        )
        top_recommendations_path = self._run_logged_step(
            "write_top5_recommendations_csv",
            lambda: save_top_recommendations_csv(output_dir, result),
        )
        trace_path = self._run_logged_step(
            "write_intraday_candidates_decision_trace_csv",
            lambda: save_decision_trace_csv(output_dir, result),
        )
        self._run_logged_step("write_input_json", lambda: write_json(input_path, asdict(candidate_input)))
        self._run_logged_step("write_result_json", lambda: write_json(result_path, result.to_dict()))

        manifest = {
            "trade_date": trade_date,
            "output_dir": str(output_dir),
            "input_file": str(input_path),
            "result_file": str(result_path),
            "csv_files": {
                "candidates": candidates_path,
                "top5_recommendations": top_recommendations_path,
                "intraday_candidates_decision_trace": trace_path,
                "stock_kline_analysis": kline_analysis_csv_path,
                "stock_kline_analysis_decision_trace": kline_trace_path,
            },
            "source_files": candidate_input.metadata.get("source_files", {}),
            "kline_review": {
                "source": "generated_after_preliminary_screen",
                "shortlist_count": len(shortlist_codes),
                "analysis_count": len(kline_result.analysis_by_code),
                "kline_csv": str(kline_csv_path),
            },
        }
        if log_file:
            manifest["log_file"] = log_file
        self._run_logged_step("write_manifest_json", lambda: write_json(output_dir / "manifest.json", manifest))
        self.logger.info(
            "DONE intraday_candidates_job duration=%.2fs trade_date=%s output_dir=%s",
            time.monotonic() - started_at,
            trade_date,
            output_dir,
        )
        return {
            "manifest": manifest,
            "input": asdict(candidate_input),
            "preliminary_result": preliminary_result.to_dict(),
            "generated_kline_result": kline_result.to_dict(),
            "result": result.to_dict(),
        }

    def run_stock_kline_review(
        self,
        output_root: Path,
        trade_date: str,
        kline_csv: Path,
        shortlist_codes: list[str],
    ):
        if not kline_csv.exists():
            raise FileNotFoundError(f"candidate kline CSV not found: {kline_csv}")
        market_cycle_dir = market_cycle_output_dir(output_root, trade_date)
        inputs = load_stock_kline_analysis_input(
            trade_date=trade_date,
            kline_csv=kline_csv,
            limit_up_csv=market_cycle_dir / "limit_up_pool.csv",
            failed_limit_up_csv=market_cycle_dir / "failed_limit_up_pool.csv",
            previous_feedback_csv=market_cycle_dir / "previous_limit_feedback.csv",
        )
        shortlist_set = {normalize_code(code) for code in shortlist_codes if normalize_code(code)}
        selected_inputs = [item for item in inputs if normalize_code(item.code) in shortlist_set]
        missing_codes = sorted(code for code in shortlist_set if code not in {normalize_code(item.code) for item in selected_inputs})
        if missing_codes:
            self.logger.warning("K-line rows missing for shortlist codes: %s", ",".join(missing_codes))
        return self.kline_analyzer.analyze(selected_inputs, trade_date)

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


def load_intraday_candidates_input(output_root: str | Path, trade_date: str) -> IntradayCandidatesInput:
    output_root = Path(output_root)
    market_cycle_dir = market_cycle_output_dir(output_root, trade_date)
    theme_selection_dir = theme_selection_output_dir(output_root, trade_date)
    market_result_path = market_cycle_dir / "result.json"
    theme_result_path = theme_selection_dir / "result.json"

    if not market_result_path.exists():
        raise FileNotFoundError(f"market cycle result not found: {market_result_path}")
    if not theme_result_path.exists():
        raise FileNotFoundError(f"theme selection result not found: {theme_result_path}")

    market_result = read_json(market_result_path)
    theme_result = read_json(theme_result_path)
    source_files = {
        "market_cycle_result": str(market_result_path),
        "theme_selection_result": str(theme_result_path),
        "limit_up_pool": str(market_cycle_dir / "limit_up_pool.csv"),
        "previous_limit_feedback": str(market_cycle_dir / "previous_limit_feedback.csv"),
        "failed_limit_up_pool": str(market_cycle_dir / "failed_limit_up_pool.csv"),
        "limit_down_pool": str(market_cycle_dir / "limit_down_pool.csv"),
        "limit_down_detected_from_snapshot": str(market_cycle_dir / "limit_down_detected_from_snapshot.csv"),
        "market_breadth_snapshot": str(market_cycle_dir / "market_breadth_snapshot.csv"),
    }

    return IntradayCandidatesInput(
        trade_date=trade_date,
        market_context=market_result.get("next_context") or {},
        theme_context=theme_result,
        limit_up_rows=read_csv_required(Path(source_files["limit_up_pool"])),
        previous_feedback_rows=read_csv_optional(Path(source_files["previous_limit_feedback"])),
        failed_limit_up_rows=read_csv_optional(Path(source_files["failed_limit_up_pool"])),
        limit_down_rows=read_csv_optional(Path(source_files["limit_down_pool"])),
        limit_down_detected_rows=read_csv_optional(Path(source_files["limit_down_detected_from_snapshot"])),
        market_breadth_rows=read_csv_optional(Path(source_files["market_breadth_snapshot"])),
        kline_analysis_by_code={},
        use_kline_score=False,
        metadata={
            "source": "upstream_module_outputs",
            "source_files": source_files,
            "kline_review_source": "not_loaded_precomputed",
        },
    )


def default_kline_csv_path(output_root: str | Path, trade_date: str) -> Path:
    return kline_cache_output_dir(output_root, trade_date) / "all_candidate_kline.csv"


def ensure_candidate_kline_csv(
    output_root: str | Path,
    trade_date: str,
    kline_csv: str | Path | None = None,
    logger: logging.Logger | None = None,
    fetcher: Callable[[Path, str], None] | None = None,
) -> Path:
    output_root = Path(output_root)
    if kline_csv:
        path = Path(kline_csv)
        if not path.exists():
            raise FileNotFoundError(f"candidate kline CSV not found: {path}")
        return path

    path = default_kline_csv_path(output_root, trade_date)
    if path.exists():
        return path

    if logger:
        logger.info("candidate K-line cache missing, fetching with mootdx: %s", path)
    (fetcher or fetch_candidate_kline_cache)(output_root, trade_date)
    if not path.exists():
        raise FileNotFoundError(f"candidate kline CSV not found after fetch: {path}")
    return path


def fetch_candidate_kline_cache(output_root: Path, trade_date: str) -> None:
    project_root = Path(__file__).resolve().parents[2]
    script_path = project_root / "scripts" / "fetch_candidate_kline_mootdx.py"
    env = dict(os.environ)
    src_path = str(project_root / "src")
    env["PYTHONPATH"] = src_path if not env.get("PYTHONPATH") else f"{src_path}{os.pathsep}{env['PYTHONPATH']}"
    subprocess.run(
        [
            sys.executable,
            str(script_path),
            "--date",
            trade_date,
            "--output-root",
            str(output_root),
        ],
        cwd=str(project_root),
        env=env,
        check=True,
    )


def select_kline_review_shortlist(result: IntradayCandidatesResult) -> list[str]:
    """Select stocks that deserve a fresh K-line review after preliminary screening."""

    selected: list[str] = []
    for item in result.candidates:
        code = normalize_code(item.get("code"))
        if not code:
            continue
        risk_flags = set(item.get("risk_flags") or [])
        if "非主板10cm" in risk_flags:
            continue
        preliminary_score = float(item.get("preliminary_score") or 0.0)
        theme_rank = safe_int(item.get("theme_rank"), 99)
        role = str(item.get("stock_role") or "")
        status = str(item.get("candidate_status") or "")

        needs_review = (
            status in {"core", "watch"}
            or preliminary_score >= 60
            or role in {"theme_leader", "height_leader", "front_runner"}
            or (theme_rank <= 3 and preliminary_score >= 55)
        )
        if needs_review:
            selected.append(code)
    return selected


def safe_int(value: Any, default: int = 0) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def save_candidates_csv(output_dir: Path, result: IntradayCandidatesResult) -> str:
    path = output_dir / "candidates.csv"
    write_csv(path, build_candidate_rows(result), CANDIDATES_CSV_FIELDS)
    return str(path)


def save_top_recommendations_csv(output_dir: Path, result: IntradayCandidatesResult, limit: int = 5) -> str:
    path = output_dir / "top5_recommendations.csv"
    write_csv(path, build_top_recommendation_rows(result, limit), TOP_RECOMMENDATIONS_CSV_FIELDS)
    return str(path)


def save_decision_trace_csv(output_dir: Path, result: IntradayCandidatesResult) -> str:
    path = output_dir / "intraday_candidates_decision_trace.csv"
    write_csv(path, build_decision_trace_rows(result), CANDIDATE_DECISION_TRACE_CSV_FIELDS)
    return str(path)


def build_top_recommendation_rows(result: IntradayCandidatesResult, limit: int = 5) -> list[dict[str, Any]]:
    rows = []
    recommended = [item for item in result.candidates if item.get("candidate_status") in {"core", "watch"}]
    for item in recommended[:limit]:
        rows.append(
            {
                "trade_date": item.get("trade_date"),
                "candidate_rank": item.get("candidate_rank"),
                "candidate_status": item.get("candidate_status"),
                "code": item.get("code"),
                "name": item.get("name"),
                "theme_name": item.get("theme_name"),
                "candidate_score": item.get("candidate_score"),
                "close_limit_probability": item.get("close_limit_probability"),
                "touch_limit_probability": item.get("touch_limit_probability"),
                "promotion_probability": item.get("promotion_probability"),
                "preliminary_score": item.get("preliminary_score"),
                "kline_score": item.get("kline_score"),
                "stock_role": item.get("stock_role"),
                "kline_cycle_phase": item.get("kline_cycle_phase"),
            }
        )
    return rows


def build_candidate_rows(result: IntradayCandidatesResult) -> list[dict[str, Any]]:
    rows = []
    for item in result.candidates:
        components = item.get("component_scores", {})
        kline_components = item.get("kline_component_scores", {})
        rows.append(
            {
                "trade_date": item.get("trade_date"),
                "candidate_rank": item.get("candidate_rank"),
                "candidate_status": item.get("candidate_status"),
                "code": item.get("code"),
                "name": item.get("name"),
                "theme_name": item.get("theme_name"),
                "theme_rank": item.get("theme_rank"),
                "theme_status": item.get("theme_status"),
                "theme_score": item.get("theme_score"),
                "preliminary_score": item.get("preliminary_score"),
                "kline_analysis_available": item.get("kline_analysis_available"),
                "kline_score": item.get("kline_score"),
                "candidate_score": item.get("candidate_score"),
                "touch_limit_probability": item.get("touch_limit_probability"),
                "close_limit_probability": item.get("close_limit_probability"),
                "promotion_probability": item.get("promotion_probability"),
                "stock_role": item.get("stock_role"),
                "stock_stage": item.get("stock_stage"),
                "kline_cycle_phase": item.get("kline_cycle_phase"),
                "trend_structure": item.get("trend_structure"),
                "volume_price_state": item.get("volume_price_state"),
                "price_position_state": item.get("price_position_state"),
                "limit_memory_state": item.get("limit_memory_state"),
                "consecutive_boards": item.get("consecutive_boards"),
                "first_limit_time": item.get("first_limit_time"),
                "last_limit_time": item.get("last_limit_time"),
                "failed_open_count": item.get("failed_open_count"),
                "seal_amount_yuan": item.get("seal_amount_yuan"),
                "seal_amount_to_float_mcap": item.get("seal_amount_to_float_mcap"),
                "turnover_pct": item.get("turnover_pct"),
                "amount_yuan": item.get("amount_yuan"),
                "float_market_cap_yuan": item.get("float_market_cap_yuan"),
                "relative_theme_position": item.get("relative_theme_position"),
                "market_context_score": components.get("market_context"),
                "theme_context_score": components.get("theme_context"),
                "stock_position_score": components.get("stock_position"),
                "limit_quality_score": components.get("limit_quality"),
                "preliminary_risk_penalty": components.get("preliminary_risk_penalty"),
                "kline_cycle_score": kline_components.get("cycle_phase"),
                "trend_structure_score": kline_components.get("trend_structure"),
                "volume_price_score": kline_components.get("volume_price"),
                "limit_memory_score": kline_components.get("limit_memory"),
                "kline_risk_penalty": kline_components.get("risk_penalty"),
                "risk_flags": join_list(item.get("risk_flags", [])),
                "score_reasons": format_reason_map(item.get("score_reasons", {})),
                "auction_watch_conditions": join_list(item.get("auction_watch_conditions", [])),
            }
        )
    return rows


def build_decision_trace_rows(result: IntradayCandidatesResult) -> list[dict[str, Any]]:
    rows = []
    market_context = result.signals.get("market_context", {}) if result.signals else {}
    for item in result.candidates:
        metrics = item.get("metrics", {})
        components = item.get("component_scores", {})
        reasons = item.get("score_reasons", {})
        enriched = {
            **metrics,
            "market_regime": market_context.get("market_regime"),
            "attack_level": market_context.get("attack_level"),
            "market_risk_flags": join_list(market_context.get("risk_flags", [])),
            "theme_rank": item.get("theme_rank"),
            "theme_status": item.get("theme_status"),
            "theme_score": item.get("theme_score"),
            "stock_role": item.get("stock_role"),
            "risk_flags": join_list(item.get("risk_flags", [])),
        }
        for indicator, definition in COMPONENT_DEFINITIONS.items():
            rows.append(
                {
                    "trade_date": item.get("trade_date"),
                    "candidate_rank": item.get("candidate_rank"),
                    "code": item.get("code"),
                    "name": item.get("name"),
                    "row_type": "component" if indicator != "preliminary_risk_penalty" else "risk",
                    "indicator": indicator,
                    "indicator_name": definition["name"],
                    "meaning": definition["meaning"],
                    "input_value": format_metric_inputs(enriched, definition["inputs"]),
                    "score": components.get(indicator),
                    "max_score": definition["max_score"],
                    "scoring_rule": definition["rule"],
                    "decision_reason": reasons.get(indicator),
                    "result_value": item.get("candidate_score"),
                }
            )
        rows.append(
            {
                "trade_date": item.get("trade_date"),
                "candidate_rank": item.get("candidate_rank"),
                "code": item.get("code"),
                "name": item.get("name"),
                "row_type": "probability",
                "indicator": "close_limit_probability",
                "indicator_name": "次日收盘封板概率",
                "meaning": "由最终候选分、个股地位、市场周期和K线概率上限合成",
                "input_value": (
                    f"candidate_score={item.get('candidate_score')}; "
                    f"kline_score={item.get('kline_score')}; stock_role={item.get('stock_role')}"
                ),
                "score": item.get("close_limit_probability"),
                "max_score": 65,
                "scoring_rule": "规则概率映射并按K线硬上限截断，第一版最高65%",
                "decision_reason": f"touch={item.get('touch_limit_probability')} close={item.get('close_limit_probability')}",
                "result_value": item.get("candidate_status"),
            }
        )
        rows.append(
            {
                "trade_date": item.get("trade_date"),
                "candidate_rank": item.get("candidate_rank"),
                "code": item.get("code"),
                "name": item.get("name"),
                "row_type": "decision",
                "indicator": "candidate_status",
                "indicator_name": "候选状态",
                "meaning": "core/watch/blocked 三层候选池判定",
                "input_value": f"risk_flags={join_list(item.get('risk_flags', []))}",
                "score": item.get("candidate_score"),
                "max_score": 100,
                "scoring_rule": "按市场周期阈值和降级规则判定",
                "decision_reason": item.get("candidate_status"),
                "result_value": item.get("candidate_status"),
            }
        )
    return rows


def read_json(path: Path) -> dict[str, Any]:
    import json

    with path.open("r", encoding="utf-8") as file:
        return json.load(file)


def read_csv_required(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        raise FileNotFoundError(f"required CSV not found: {path}")
    return read_csv_optional(path)


def read_csv_optional(path: Path | None) -> list[dict[str, Any]]:
    if path is None or not path.exists():
        return []
    with path.open("r", encoding="utf-8-sig", newline="") as file:
        return list(csv.DictReader(file))


def format_metric_inputs(metrics: dict[str, Any], keys: list[str]) -> str:
    return "; ".join(f"{key}={metrics.get(key)}" for key in keys)


def join_list(values: list[Any]) -> str:
    return "、".join(str(value) for value in values if value not in (None, ""))


def format_reason_map(values: dict[str, str]) -> str:
    return "；".join(f"{key}:{value}" for key, value in values.items())
