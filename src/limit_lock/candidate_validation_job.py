"""Validate prior recommendations against next-day limit-up outcomes."""

from __future__ import annotations

import csv
import logging
import time
from pathlib import Path
from typing import Any

from .market_cycle_job import normalize_trade_date, write_csv, write_json
from .output_paths import (
    candidate_validation_output_dir,
    intraday_candidates_output_dir,
    market_cycle_output_dir,
)


VALIDATION_CSV_FIELDS = [
    "selection_date",
    "validation_date",
    "validation_rank",
    "code",
    "name",
    "theme_name",
    "predicted_rank",
    "predicted_status",
    "predicted_score",
    "predicted_close_limit_probability",
    "predicted_touch_limit_probability",
    "actual_outcome",
    "close_limit_hit",
    "touch_limit_hit",
    "limit_quality_grade",
    "limit_quality_score",
    "today_change_pct",
    "today_price",
    "first_limit_time",
    "last_limit_time",
    "failed_open_count",
    "consecutive_boards",
    "seal_amount_yuan",
    "seal_amount_to_float_mcap",
    "turnover_pct",
    "amount_yuan",
    "today_industry",
    "data_source",
    "validation_reason",
]

SUMMARY_CSV_FIELDS = [
    "selection_date",
    "validation_date",
    "sample_count",
    "close_limit_hits",
    "touch_limit_hits",
    "failed_limit_count",
    "no_touch_count",
    "close_limit_hit_rate_pct",
    "touch_limit_hit_rate_pct",
    "strong_quality_count",
    "avg_limit_quality_score",
    "hit_codes",
    "failed_limit_codes",
    "output_file",
]


class DailyCandidateValidationJob:
    """Validate yesterday's recommended stocks using today's market-cycle data."""

    def __init__(self, logger: logging.Logger | None = None):
        self.logger = logger or logging.getLogger(__name__)

    def run(
        self,
        selection_date: str,
        validation_date: str | None = None,
        output_root: str | Path = "outputs",
        selection_csv: str | Path | None = None,
        log_file: str | None = None,
    ) -> dict[str, Any]:
        started_at = time.monotonic()
        selection_date = normalize_trade_date(selection_date)
        validation_date = normalize_trade_date(validation_date)
        output_root = Path(output_root)
        output_dir = candidate_validation_output_dir(output_root, validation_date)
        output_dir.mkdir(parents=True, exist_ok=True)

        self.logger.info(
            "START candidate_validation_job selection_date=%s validation_date=%s output_dir=%s",
            selection_date,
            validation_date,
            output_dir,
        )
        validation_input = self._run_logged_step(
            "load_candidate_validation_input",
            lambda: load_candidate_validation_input(output_root, selection_date, validation_date, selection_csv),
        )
        rows = self._run_logged_step(
            "build_candidate_validation_rows",
            lambda: build_candidate_validation_rows(validation_input),
        )
        summary_rows = [build_summary_row(selection_date, validation_date, rows, output_dir / "candidate_validation.csv")]

        validation_csv = self._run_logged_step(
            "write_candidate_validation_csv",
            lambda: save_validation_csv(output_dir, rows),
        )
        summary_csv = self._run_logged_step(
            "write_candidate_validation_summary_csv",
            lambda: save_summary_csv(output_dir, summary_rows),
        )

        manifest = {
            "selection_date": selection_date,
            "validation_date": validation_date,
            "output_dir": str(output_dir),
            "csv_files": {
                "candidate_validation": validation_csv,
                "candidate_validation_summary": summary_csv,
            },
            "source_files": validation_input["source_files"],
        }
        if log_file:
            manifest["log_file"] = log_file
        self._run_logged_step("write_manifest_json", lambda: write_json(output_dir / "manifest.json", manifest))
        self.logger.info(
            "DONE candidate_validation_job duration=%.2fs selection_date=%s validation_date=%s output_dir=%s",
            time.monotonic() - started_at,
            selection_date,
            validation_date,
            output_dir,
        )
        return {"manifest": manifest, "rows": rows, "summary": summary_rows[0]}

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


def default_selection_csv(output_root: str | Path, selection_date: str) -> Path:
    return intraday_candidates_output_dir(output_root, selection_date) / "top5_recommendations.csv"


def load_candidate_validation_input(
    output_root: str | Path,
    selection_date: str,
    validation_date: str,
    selection_csv: str | Path | None = None,
) -> dict[str, Any]:
    output_root = Path(output_root)
    selection_path = Path(selection_csv) if selection_csv else default_selection_csv(output_root, selection_date)
    market_dir = market_cycle_output_dir(output_root, validation_date)
    limit_up_path = market_dir / "limit_up_pool.csv"
    failed_limit_path = market_dir / "failed_limit_up_pool.csv"
    breadth_path = market_dir / "market_breadth_snapshot.csv"
    if not selection_path.exists():
        raise FileNotFoundError(f"selection CSV not found: {selection_path}")
    if not limit_up_path.exists():
        raise FileNotFoundError(f"validation limit-up pool not found: {limit_up_path}")

    return {
        "selection_date": selection_date,
        "validation_date": validation_date,
        "selection_rows": read_csv_required(selection_path),
        "limit_up_by_code": group_by_code(read_csv_required(limit_up_path)),
        "failed_limit_by_code": group_by_code(read_csv_optional(failed_limit_path)),
        "snapshot_by_code": group_by_code(read_csv_optional(breadth_path)),
        "source_files": {
            "selection_csv": str(selection_path),
            "limit_up_pool": str(limit_up_path),
            "failed_limit_up_pool": str(failed_limit_path),
            "market_breadth_snapshot": str(breadth_path),
        },
    }


def build_candidate_validation_rows(data: dict[str, Any]) -> list[dict[str, Any]]:
    rows = []
    for index, pick in enumerate(data["selection_rows"], start=1):
        code = normalize_code(pick.get("code"))
        limit_up = data["limit_up_by_code"].get(code, {})
        failed_limit = data["failed_limit_by_code"].get(code, {})
        snapshot = data["snapshot_by_code"].get(code, {})
        rows.append(
            build_validation_row(
                data["selection_date"],
                data["validation_date"],
                index,
                pick,
                limit_up,
                failed_limit,
                snapshot,
            )
        )
    return rows


def build_validation_row(
    selection_date: str,
    validation_date: str,
    validation_rank: int,
    pick: dict[str, Any],
    limit_up: dict[str, Any],
    failed_limit: dict[str, Any],
    snapshot: dict[str, Any],
) -> dict[str, Any]:
    if limit_up:
        quality = score_limit_quality(limit_up)
        outcome = "closed_limit"
        close_hit = True
        touch_hit = True
        today = limit_up
        reason = quality["reason"]
        data_source = "limit_up_pool"
    elif failed_limit:
        quality = score_failed_limit_quality(failed_limit)
        outcome = "failed_limit"
        close_hit = False
        touch_hit = True
        today = failed_limit
        reason = quality["reason"]
        data_source = "failed_limit_up_pool"
    else:
        quality = {"grade": "no_touch", "score": 0, "reason": "未进入涨停池或炸板池"}
        outcome = classify_no_touch_outcome(snapshot)
        close_hit = False
        touch_hit = False
        today = snapshot
        reason = quality["reason"]
        data_source = "market_breadth_snapshot" if snapshot else "missing_snapshot"

    return {
        "selection_date": selection_date,
        "validation_date": validation_date,
        "validation_rank": validation_rank,
        "code": normalize_code(pick.get("code")),
        "name": pick.get("name") or today.get("name"),
        "theme_name": pick.get("theme_name") or today.get("industry"),
        "predicted_rank": pick.get("candidate_rank"),
        "predicted_status": pick.get("candidate_status"),
        "predicted_score": pick.get("candidate_score"),
        "predicted_close_limit_probability": pick.get("close_limit_probability"),
        "predicted_touch_limit_probability": pick.get("touch_limit_probability"),
        "actual_outcome": outcome,
        "close_limit_hit": close_hit,
        "touch_limit_hit": touch_hit,
        "limit_quality_grade": quality["grade"],
        "limit_quality_score": quality["score"],
        "today_change_pct": first_non_empty(today.get("change_pct"), today.get("current_change_pct")),
        "today_price": first_non_empty(today.get("latest_price"), today.get("current_price")),
        "first_limit_time": today.get("first_limit_time"),
        "last_limit_time": today.get("last_limit_time"),
        "failed_open_count": today.get("failed_open_count"),
        "consecutive_boards": today.get("consecutive_boards"),
        "seal_amount_yuan": today.get("seal_amount_yuan"),
        "seal_amount_to_float_mcap": seal_amount_to_float_mcap(today),
        "turnover_pct": first_non_empty(today.get("turnover_pct"), today.get("current_turnover_pct")),
        "amount_yuan": first_non_empty(today.get("amount_yuan"), today.get("current_amount_yuan")),
        "today_industry": today.get("industry"),
        "data_source": data_source,
        "validation_reason": reason,
    }


def score_limit_quality(row: dict[str, Any]) -> dict[str, Any]:
    first_time = time_as_int(row.get("first_limit_time"))
    failed_open = to_float(row.get("failed_open_count")) or 0.0
    seal_ratio = seal_amount_to_float_mcap(row)
    turnover = to_float(row.get("turnover_pct")) or 0.0

    if first_time <= 93500:
        time_score, time_reason = 30, "早盘强封"
    elif first_time <= 100000:
        time_score, time_reason = 24, "10点前封板"
    elif first_time <= 103000:
        time_score, time_reason = 18, "10:30前封板"
    elif first_time <= 113000:
        time_score, time_reason = 12, "上午封板偏后"
    else:
        time_score, time_reason = 6, "午后或尾盘封板"

    if failed_open == 0:
        failed_score, failed_reason = 25, "未开板"
    elif failed_open <= 1:
        failed_score, failed_reason = 20, "小幅分歧回封"
    elif failed_open <= 2:
        failed_score, failed_reason = 14, "分歧回封"
    elif failed_open <= 4:
        failed_score, failed_reason = 8, "多次开板"
    else:
        failed_score, failed_reason = 2, "反复开板"

    if seal_ratio >= 0.01:
        seal_score, seal_reason = 25, "封单强"
    elif seal_ratio >= 0.005:
        seal_score, seal_reason = 20, "封单较强"
    elif seal_ratio >= 0.002:
        seal_score, seal_reason = 12, "封单一般"
    else:
        seal_score, seal_reason = 5, "封单偏弱"

    if 3 <= turnover <= 20:
        turnover_score, turnover_reason = 10, "换手健康"
    elif 1 <= turnover < 35:
        turnover_score, turnover_reason = 8, "换手可接受"
    elif turnover < 1:
        turnover_score, turnover_reason = 5, "缩量一致"
    else:
        turnover_score, turnover_reason = 4, "换手过高"

    score = round(min(100.0, time_score + failed_score + seal_score + turnover_score), 2)
    if score >= 85:
        grade = "strong_sealed"
    elif score >= 70:
        grade = "good_sealed"
    elif score >= 55:
        grade = "divergence_resealed"
    else:
        grade = "weak_sealed"
    return {
        "grade": grade,
        "score": score,
        "reason": "；".join([time_reason, failed_reason, seal_reason, turnover_reason]),
    }


def score_failed_limit_quality(row: dict[str, Any]) -> dict[str, Any]:
    failed_open = to_float(row.get("failed_open_count")) or 0.0
    score = round(max(0.0, 45.0 - failed_open * 4.0), 2)
    return {
        "grade": "failed_limit_opened",
        "score": score,
        "reason": f"盘中触及涨停但未封住，开板次数={failed_open:g}",
    }


def classify_no_touch_outcome(snapshot: dict[str, Any]) -> str:
    change_pct = to_float(snapshot.get("change_pct"))
    if change_pct is None:
        return "no_touch_missing_snapshot"
    if change_pct >= 5:
        return "no_touch_strong_up"
    if change_pct > 0:
        return "no_touch_up"
    if change_pct <= -5:
        return "no_touch_weak_down"
    return "no_touch_flat_or_down"


def build_summary_row(selection_date: str, validation_date: str, rows: list[dict[str, Any]], output_file: Path) -> dict[str, Any]:
    sample_count = len(rows)
    close_hits = [row for row in rows if bool(row.get("close_limit_hit"))]
    touch_hits = [row for row in rows if bool(row.get("touch_limit_hit"))]
    failed_limits = [row for row in rows if row.get("actual_outcome") == "failed_limit"]
    no_touch_count = sum(1 for row in rows if not bool(row.get("touch_limit_hit")))
    quality_scores = [to_float(row.get("limit_quality_score")) or 0.0 for row in rows]
    return {
        "selection_date": selection_date,
        "validation_date": validation_date,
        "sample_count": sample_count,
        "close_limit_hits": len(close_hits),
        "touch_limit_hits": len(touch_hits),
        "failed_limit_count": len(failed_limits),
        "no_touch_count": no_touch_count,
        "close_limit_hit_rate_pct": round(len(close_hits) / sample_count * 100, 2) if sample_count else 0.0,
        "touch_limit_hit_rate_pct": round(len(touch_hits) / sample_count * 100, 2) if sample_count else 0.0,
        "strong_quality_count": sum(1 for row in rows if row.get("limit_quality_grade") == "strong_sealed"),
        "avg_limit_quality_score": round(sum(quality_scores) / sample_count, 2) if sample_count else 0.0,
        "hit_codes": "、".join(row.get("code", "") for row in close_hits),
        "failed_limit_codes": "、".join(row.get("code", "") for row in failed_limits),
        "output_file": str(output_file),
    }


def save_validation_csv(output_dir: Path, rows: list[dict[str, Any]]) -> str:
    path = output_dir / "candidate_validation.csv"
    write_csv(path, rows, VALIDATION_CSV_FIELDS)
    return str(path)


def save_summary_csv(output_dir: Path, rows: list[dict[str, Any]]) -> str:
    path = output_dir / "candidate_validation_summary.csv"
    write_csv(path, rows, SUMMARY_CSV_FIELDS)
    return str(path)


def read_csv_required(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        raise FileNotFoundError(f"required CSV not found: {path}")
    return read_csv_optional(path)


def read_csv_optional(path: Path | None) -> list[dict[str, Any]]:
    if path is None or not path.exists():
        return []
    with path.open("r", encoding="utf-8-sig", newline="") as file:
        return list(csv.DictReader(file))


def group_by_code(rows: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    return {normalize_code(row.get("code")): row for row in rows if normalize_code(row.get("code"))}


def normalize_code(value: Any) -> str:
    text = str(value or "").strip()
    return text.zfill(6) if text.isdigit() else text


def first_non_empty(*values: Any) -> Any:
    for value in values:
        if value not in (None, ""):
            return value
    return ""


def seal_amount_to_float_mcap(row: dict[str, Any]) -> float:
    existing = to_float(row.get("seal_amount_to_float_mcap"))
    if existing is not None:
        return round(existing, 6)
    seal = to_float(row.get("seal_amount_yuan")) or 0.0
    float_mcap = to_float(row.get("float_market_cap_yuan")) or 0.0
    return round(seal / float_mcap, 6) if float_mcap else 0.0


def time_as_int(value: Any) -> int:
    text = str(value or "").strip().replace(":", "")
    if not text:
        return 240000
    return int(text.zfill(6)[:6]) if text.isdigit() else 240000


def to_float(value: Any) -> float | None:
    if value in (None, ""):
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None
