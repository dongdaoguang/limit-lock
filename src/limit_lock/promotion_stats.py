"""Incremental promotion-rate statistics from daily output packages."""

from __future__ import annotations

import csv
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

from .market_cycle_job import normalize_trade_date
from .output_paths import compact_trade_date, date_output_dir, market_cycle_output_dir


PROMOTION_STATS_FIELDS = [
    "trade_date",
    "previous_trade_date",
    "yesterday_limit_up_count",
    "today_limit_up_count",
    "today_continuation_count",
    "continuation_rate_pct",
    "feedback_promoted_count",
    "feedback_promotion_rate_pct",
    "first_board_count",
    "highest_consecutive_boards",
    "data_quality",
    "source_dir",
    "updated_at",
]


@dataclass(frozen=True)
class PromotionStats:
    """One trade day's limit-up continuation statistics."""

    trade_date: str
    previous_trade_date: str
    yesterday_limit_up_count: int
    today_limit_up_count: int
    today_continuation_count: int
    continuation_rate_pct: float | None
    feedback_promoted_count: int
    feedback_promotion_rate_pct: float | None
    first_board_count: int
    highest_consecutive_boards: int
    data_quality: str
    source_dir: str
    updated_at: str

    def to_row(self) -> dict[str, Any]:
        return {
            "trade_date": self.trade_date,
            "previous_trade_date": self.previous_trade_date,
            "yesterday_limit_up_count": self.yesterday_limit_up_count,
            "today_limit_up_count": self.today_limit_up_count,
            "today_continuation_count": self.today_continuation_count,
            "continuation_rate_pct": format_optional_float(self.continuation_rate_pct),
            "feedback_promoted_count": self.feedback_promoted_count,
            "feedback_promotion_rate_pct": format_optional_float(self.feedback_promotion_rate_pct),
            "first_board_count": self.first_board_count,
            "highest_consecutive_boards": self.highest_consecutive_boards,
            "data_quality": self.data_quality,
            "source_dir": self.source_dir,
            "updated_at": self.updated_at,
        }


def update_promotion_stats_csv(
    output_root: str | Path = "outputs",
    summary_csv: str | Path | None = None,
    trade_date: str | None = None,
) -> dict[str, Any]:
    """Scan output packages and upsert promotion-rate rows into one CSV."""

    output_root = Path(output_root)
    summary_path = Path(summary_csv) if summary_csv else output_root / "limit_up_promotion_stats.csv"
    target_dates = [normalize_trade_date(trade_date)] if trade_date else discover_trade_dates(output_root)

    existing_rows = read_existing_rows(summary_path)
    rows_by_date = {str(row.get("trade_date")): row for row in existing_rows if row.get("trade_date")}
    stats_rows = []
    skipped_dates = []
    updated_at = datetime.now().isoformat(timespec="seconds")

    for target_date in target_dates:
        try:
            stats = build_promotion_stats(output_root, target_date, updated_at=updated_at)
        except FileNotFoundError as error:
            skipped_dates.append({"trade_date": target_date, "reason": str(error)})
            continue
        row = stats.to_row()
        rows_by_date[target_date] = row
        stats_rows.append(row)

    merged_rows = sorted(rows_by_date.values(), key=lambda row: compact_trade_date(str(row.get("trade_date") or "")))
    write_stats_csv(summary_path, merged_rows)
    return {
        "summary_csv": str(summary_path),
        "updated_count": len(stats_rows),
        "total_count": len(merged_rows),
        "updated_dates": [row["trade_date"] for row in stats_rows],
        "skipped_dates": skipped_dates,
    }


def build_promotion_stats(output_root: str | Path, trade_date: str, updated_at: str | None = None) -> PromotionStats:
    output_root = Path(output_root)
    trade_date = normalize_trade_date(trade_date)
    market_dir = market_cycle_output_dir(output_root, trade_date)
    limit_up_path = market_dir / "limit_up_pool.csv"
    feedback_path = market_dir / "previous_limit_feedback.csv"

    if not limit_up_path.exists():
        raise FileNotFoundError(f"limit_up_pool.csv not found: {limit_up_path}")

    limit_up_rows = read_csv(limit_up_path)
    feedback_rows = read_csv(feedback_path) if feedback_path.exists() else []
    previous_trade_date = infer_previous_trade_date(feedback_rows, output_root, trade_date)
    yesterday_limit_up_count = len(feedback_rows)
    data_quality_flags = []

    if not feedback_rows:
        fallback_count = previous_limit_up_count_from_outputs(output_root, previous_trade_date)
        if fallback_count is not None:
            yesterday_limit_up_count = fallback_count
            data_quality_flags.append("previous_count_from_previous_output")
        else:
            data_quality_flags.append("missing_previous_limit_feedback")

    boards = [to_int(row.get("consecutive_boards")) for row in limit_up_rows]
    today_continuation_count = sum(1 for value in boards if value >= 2)
    first_board_count = sum(1 for value in boards if value == 1)
    feedback_promoted_count = sum(1 for row in feedback_rows if parse_bool(row.get("is_promoted")))

    continuation_rate = ratio_pct(today_continuation_count, yesterday_limit_up_count)
    feedback_promotion_rate = ratio_pct(feedback_promoted_count, yesterday_limit_up_count)
    if feedback_rows and feedback_promoted_count != today_continuation_count:
        data_quality_flags.append("continuation_count_differs_from_feedback")

    return PromotionStats(
        trade_date=trade_date,
        previous_trade_date=previous_trade_date,
        yesterday_limit_up_count=yesterday_limit_up_count,
        today_limit_up_count=len(limit_up_rows),
        today_continuation_count=today_continuation_count,
        continuation_rate_pct=continuation_rate,
        feedback_promoted_count=feedback_promoted_count,
        feedback_promotion_rate_pct=feedback_promotion_rate,
        first_board_count=first_board_count,
        highest_consecutive_boards=max(boards or [0]),
        data_quality="ok" if not data_quality_flags else ";".join(data_quality_flags),
        source_dir=str(market_dir),
        updated_at=updated_at or datetime.now().isoformat(timespec="seconds"),
    )


def discover_trade_dates(output_root: str | Path) -> list[str]:
    root = Path(output_root)
    if not root.exists():
        return []
    dates = []
    for path in root.iterdir():
        if not path.is_dir():
            continue
        name = path.name
        if len(name) == 8 and name.isdigit() and (path / "1_market_cycle").exists():
            dates.append(normalize_trade_date(name))
    return sorted(dates, key=compact_trade_date)


def infer_previous_trade_date(feedback_rows: list[dict[str, Any]], output_root: Path, trade_date: str) -> str:
    for row in feedback_rows:
        value = str(row.get("previous_trade_date") or "").strip()
        if value:
            return normalize_trade_date(value)

    dates = discover_trade_dates(output_root)
    compact_current = compact_trade_date(trade_date)
    previous_dates = [item for item in dates if compact_trade_date(item) < compact_current]
    return previous_dates[-1] if previous_dates else ""


def previous_limit_up_count_from_outputs(output_root: Path, previous_trade_date: str) -> int | None:
    if not previous_trade_date:
        return None
    previous_path = market_cycle_output_dir(output_root, previous_trade_date) / "limit_up_pool.csv"
    if not previous_path.exists():
        return None
    return len(read_csv(previous_path))


def read_existing_rows(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    return read_csv(path)


def read_csv(path: Path) -> list[dict[str, Any]]:
    with path.open("r", encoding="utf-8-sig", newline="") as file:
        return list(csv.DictReader(file))


def write_stats_csv(path: Path, rows: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8-sig", newline="") as file:
        writer = csv.DictWriter(file, fieldnames=PROMOTION_STATS_FIELDS)
        writer.writeheader()
        for row in rows:
            writer.writerow({field: row.get(field, "") for field in PROMOTION_STATS_FIELDS})


def ratio_pct(numerator: int, denominator: int) -> float | None:
    if denominator <= 0:
        return None
    return round(numerator / denominator * 100, 2)


def format_optional_float(value: float | None) -> str:
    return "" if value is None else f"{value:.2f}"


def to_int(value: Any) -> int:
    if value in (None, "", "-", "None"):
        return 0
    try:
        return int(float(value))
    except (TypeError, ValueError):
        return 0


def parse_bool(value: Any) -> bool:
    return str(value).strip().lower() in {"true", "1", "yes", "y"}
