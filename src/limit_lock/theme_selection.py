"""Theme and sector selection for the limit-up trading workflow."""

from __future__ import annotations

from dataclasses import dataclass, field
from statistics import median
from typing import Any

from .contracts import ModuleResult


@dataclass(frozen=True)
class ThemeSelectionInput:
    """Daily limit-up and feedback data used to rank market themes."""

    trade_date: str
    market_context: dict[str, Any]
    limit_up_rows: list[dict[str, Any]]
    previous_feedback_rows: list[dict[str, Any]] = field(default_factory=list)
    failed_limit_up_rows: list[dict[str, Any]] = field(default_factory=list)
    limit_down_rows: list[dict[str, Any]] = field(default_factory=list)
    limit_down_detected_rows: list[dict[str, Any]] = field(default_factory=list)
    market_breadth_rows: list[dict[str, Any]] = field(default_factory=list)
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class ThemeSelectionResult(ModuleResult):
    """Theme selection result with ranked themes for downstream stock selection."""

    selected_themes: list[dict[str, Any]] = field(default_factory=list)
    watch_themes: list[dict[str, Any]] = field(default_factory=list)
    blocked_themes: list[dict[str, Any]] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        data = super().to_dict()
        data.update(
            {
                "selected_themes": self.selected_themes,
                "watch_themes": self.watch_themes,
                "blocked_themes": self.blocked_themes,
            }
        )
        return data


class ThemeSelectionAnalyzer:
    """Rank market themes using limit-up strength, feedback, and cycle context."""

    module_name = "theme_selection"

    def analyze(self, data: ThemeSelectionInput) -> ThemeSelectionResult:
        tradable_rows = [
            row for row in data.limit_up_rows if is_main_board_10cm(row_code(row), row_name(row))
        ]
        market_context = data.market_context or {}
        allow_trade = bool(market_context.get("allow_trade", False))

        if not tradable_rows:
            return self._empty_result(data, allow_trade)

        grouped = group_by_theme(tradable_rows)
        previous_by_theme = group_by_previous_theme(data.previous_feedback_rows)
        failed_by_theme = group_by_theme(data.failed_limit_up_rows)
        limit_down_by_theme = group_by_theme(data.limit_down_rows)

        candidates = []
        for theme_name, rows in grouped.items():
            candidate = self._build_candidate(
                data.trade_date,
                theme_name,
                rows,
                previous_by_theme.get(theme_name, []),
                failed_by_theme.get(theme_name, []),
                limit_down_by_theme.get(theme_name, []),
                market_context,
            )
            candidates.append(candidate)

        candidates.sort(key=lambda item: (-item["score"], item["theme_name"]))
        for index, candidate in enumerate(candidates, start=1):
            candidate["rank"] = index

        selected_themes = [item for item in candidates if item["status"] == "pass"]
        watch_themes = [item for item in candidates if item["status"] == "watch"]
        blocked_themes = [item for item in candidates if item["status"] == "block"]
        top_theme = candidates[0]
        status = self._result_status(selected_themes, watch_themes, allow_trade)
        result_risk_flags = merge_risk_flags(
            list(market_context.get("risk_flags") or []),
            top_theme.get("risk_flags", []),
        )

        next_context = {
            "trade_date": data.trade_date,
            "allowed_themes": [item["theme_name"] for item in selected_themes],
            "watch_themes": [item["theme_name"] for item in watch_themes],
            "blocked_themes": [item["theme_name"] for item in blocked_themes],
            "market_regime": market_context.get("market_regime"),
            "market_score": market_context.get("market_score"),
            "attack_level": market_context.get("attack_level"),
            "allow_trade": allow_trade and bool(selected_themes),
            "max_position_pct": market_context.get("max_position_pct", 0.0),
            "preferred_next_modules": ["intraday_candidates"] if selected_themes else [],
        }

        return ThemeSelectionResult(
            module=self.module_name,
            trade_date=data.trade_date,
            status=status,
            score=top_theme["score"],
            summary=self._summary(top_theme, selected_themes, watch_themes, market_context),
            signals={
                "market_context": market_context,
                "theme_count": len(candidates),
                "selected_theme_count": len(selected_themes),
                "watch_theme_count": len(watch_themes),
                "blocked_theme_count": len(blocked_themes),
                "top_theme": top_theme,
                "themes": candidates,
                "metadata": data.metadata,
            },
            risk_flags=result_risk_flags,
            next_context=next_context,
            selected_themes=selected_themes,
            watch_themes=watch_themes,
            blocked_themes=blocked_themes,
        )

    def _build_candidate(
        self,
        trade_date: str,
        theme_name: str,
        rows: list[dict[str, Any]],
        previous_rows: list[dict[str, Any]],
        failed_rows: list[dict[str, Any]],
        limit_down_rows: list[dict[str, Any]],
        market_context: dict[str, Any],
    ) -> dict[str, Any]:
        metrics = build_theme_metrics(theme_name, rows, previous_rows, failed_rows, limit_down_rows)
        component_scores, score_reasons = self._score_components(metrics)
        score = round(sum(component_scores.values()), 2)
        risk_flags = self._risk_flags(metrics)
        status = self._theme_status(score, risk_flags, market_context)
        member_codes = [row_code(row) for row in rows if row_code(row)]
        member_names = [row_name(row) for row in rows if row_name(row)]

        return {
            "trade_date": trade_date,
            "rank": 0,
            "theme_name": theme_name,
            "status": status,
            "score": score,
            "component_scores": component_scores,
            "score_reasons": score_reasons,
            "metrics": metrics,
            "risk_flags": risk_flags,
            "source_tags": [theme_name],
            "member_stock_count": len(member_codes),
            "member_codes": member_codes,
            "member_names": member_names,
            "limit_up_count": metrics["limit_up_count"],
            "max_consecutive_boards": metrics["max_consecutive_boards"],
            "earliest_first_limit_time": metrics["earliest_first_limit_time"],
        }

    def _score_components(
        self, metrics: dict[str, Any]
    ) -> tuple[dict[str, float], dict[str, str]]:
        heat, heat_reason = score_heat(metrics)
        leadership, leadership_reason = score_leadership(metrics)
        quality, quality_reason = score_limit_quality(metrics)
        continuity, continuity_reason = score_continuity(metrics)
        capacity, capacity_reason = score_capacity(metrics)
        consensus, consensus_reason = score_consensus(metrics)
        return (
            {
                "heat": heat,
                "leadership": leadership,
                "limit_quality": quality,
                "continuity": continuity,
                "capacity": capacity,
                "consensus": consensus,
            },
            {
                "heat": heat_reason,
                "leadership": leadership_reason,
                "limit_quality": quality_reason,
                "continuity": continuity_reason,
                "capacity": capacity_reason,
                "consensus": consensus_reason,
            },
        )

    @staticmethod
    def _risk_flags(metrics: dict[str, Any]) -> list[str]:
        flags = []
        if metrics["limit_up_count"] == 1:
            flags.append("题材独苗")
        if metrics["late_board_ratio"] >= 0.5 and metrics["limit_up_count"] >= 2:
            flags.append("后排为主")
        if metrics["avg_failed_open_count"] >= 2 or metrics["failed_pool_count"] >= metrics["limit_up_count"]:
            flags.append("炸板偏多")
        if metrics["seal_amount_to_float_mcap"] < 0.003:
            flags.append("封单偏弱")
        if metrics["previous_sample_count"] == 0:
            flags.append("数据不足")
        if metrics["theme_promotion_rate_pct"] is not None and metrics["theme_promotion_rate_pct"] < 25:
            flags.append("持续性不足")
        if metrics["theme_avg_next_day_premium_pct"] is not None and metrics["theme_avg_next_day_premium_pct"] < 0:
            if "持续性不足" not in flags:
                flags.append("持续性不足")
        if metrics["theme_high_board_negative_count"] > 0:
            flags.append("高位负反馈")
        if metrics["total_amount_yuan"] < 1_000_000_000:
            flags.append("容量不足")
        if metrics["consensus_source"] == "industry_fallback":
            flags.append("题材不纯")
        return flags

    def _theme_status(
        self,
        score: float,
        risk_flags: list[str],
        market_context: dict[str, Any],
    ) -> str:
        regime = str(market_context.get("market_regime") or "混沌")
        allow_trade = bool(market_context.get("allow_trade", False))
        pass_threshold, watch_threshold = regime_thresholds(regime)

        severe_market_flags = {"昨日涨停负溢价", "高位股负反馈", "炸板率偏高"}
        if severe_market_flags.intersection(set(market_context.get("risk_flags") or [])):
            pass_threshold += 5

        if not allow_trade:
            return "watch" if score >= watch_threshold else "block"

        if score < watch_threshold:
            return "block"
        if score < pass_threshold:
            return "watch"

        downgrade_flags = {"题材独苗", "高位负反馈"}
        if downgrade_flags.intersection(risk_flags):
            return "watch"
        if "炸板偏多" in risk_flags and regime != "主升":
            return "watch"
        if "题材不纯" in risk_flags and score < 80:
            return "watch"
        return "pass"

    @staticmethod
    def _result_status(
        selected_themes: list[dict[str, Any]],
        watch_themes: list[dict[str, Any]],
        allow_trade: bool,
    ) -> str:
        if selected_themes and allow_trade:
            return "pass"
        if selected_themes or watch_themes:
            return "watch"
        return "block"

    @staticmethod
    def _summary(
        top_theme: dict[str, Any],
        selected_themes: list[dict[str, Any]],
        watch_themes: list[dict[str, Any]],
        market_context: dict[str, Any],
    ) -> str:
        regime = market_context.get("market_regime", "未知")
        if selected_themes:
            names = "、".join(item["theme_name"] for item in selected_themes[:3])
            return f"市场周期为{regime}，最强题材为{names}，可进入候选股筛选。"
        if watch_themes:
            names = "、".join(item["theme_name"] for item in watch_themes[:3])
            return f"市场周期为{regime}，当前仅观察{names}，暂不直接放入交易白名单。"
        return f"市场周期为{regime}，题材强度不足，最强方向{top_theme['theme_name']}仍未达标。"

    def _empty_result(self, data: ThemeSelectionInput, allow_trade: bool) -> ThemeSelectionResult:
        return ThemeSelectionResult(
            module=self.module_name,
            trade_date=data.trade_date,
            status="block",
            score=0.0,
            summary="没有可用的主板10cm涨停题材样本，题材模块阻断。",
            signals={
                "market_context": data.market_context,
                "theme_count": 0,
                "selected_theme_count": 0,
                "metadata": data.metadata,
            },
            risk_flags=["涨停样本不足"],
            next_context={
                "trade_date": data.trade_date,
                "allowed_themes": [],
                "watch_themes": [],
                "blocked_themes": [],
                "allow_trade": False,
                "preferred_next_modules": [],
                "market_regime": data.market_context.get("market_regime"),
                "attack_level": data.market_context.get("attack_level"),
                "max_position_pct": data.market_context.get("max_position_pct", 0.0),
            },
        )


def build_theme_metrics(
    theme_name: str,
    rows: list[dict[str, Any]],
    previous_rows: list[dict[str, Any]],
    failed_rows: list[dict[str, Any]],
    limit_down_rows: list[dict[str, Any]],
) -> dict[str, Any]:
    boards = [to_int(row.get("consecutive_boards")) for row in rows]
    first_times = [format_hhmmss(row.get("first_limit_time")) for row in rows if row.get("first_limit_time")]
    failed_counts = [to_float(row.get("failed_open_count")) or 0.0 for row in rows]
    seal_amounts = [to_float(row.get("seal_amount_yuan")) or 0.0 for row in rows]
    amounts = [to_float(row.get("amount_yuan")) or 0.0 for row in rows]
    float_caps = [to_float(row.get("float_market_cap_yuan")) or 0.0 for row in rows]

    promoted_count = sum(1 for row in previous_rows if parse_bool(row.get("is_promoted")))
    high_negative_count = sum(1 for row in previous_rows if parse_bool(row.get("is_high_board_negative")))
    premium_values = [
        value
        for value in (to_float(row.get("current_change_pct")) for row in previous_rows)
        if value is not None
    ]
    previous_sample_count = len(previous_rows)
    promotion_rate_pct = (
        round(promoted_count / previous_sample_count * 100, 2)
        if previous_sample_count
        else None
    )
    avg_premium = round(sum(premium_values) / len(premium_values), 2) if premium_values else None

    limit_up_count = len(rows)
    front_row_count = sum(1 for item in first_times if time_as_int(item) <= 100000)
    late_board_count = sum(1 for item in first_times if time_as_int(item) >= 103000)
    total_float_cap = sum(float_caps)
    total_seal = sum(seal_amounts)

    return {
        "theme_name": theme_name,
        "limit_up_count": limit_up_count,
        "first_board_count": sum(1 for value in boards if value <= 1),
        "second_board_count": sum(1 for value in boards if value == 2),
        "high_board_count": sum(1 for value in boards if value >= 3),
        "max_consecutive_boards": max(boards or [0]),
        "earliest_first_limit_time": min(first_times) if first_times else "",
        "front_row_count": front_row_count,
        "late_board_count": late_board_count,
        "late_board_ratio": round(late_board_count / limit_up_count, 4) if limit_up_count else 0.0,
        "avg_failed_open_count": round(sum(failed_counts) / limit_up_count, 2) if limit_up_count else 0.0,
        "zero_failed_ratio": round(sum(1 for value in failed_counts if value == 0) / limit_up_count, 4)
        if limit_up_count
        else 0.0,
        "failed_pool_count": len(failed_rows),
        "limit_down_count": len(limit_down_rows),
        "total_seal_amount_yuan": round(total_seal, 2),
        "total_amount_yuan": round(sum(amounts), 2),
        "median_amount_yuan": round(median(amounts), 2) if amounts else 0.0,
        "median_float_market_cap_yuan": round(median(float_caps), 2) if float_caps else 0.0,
        "seal_amount_to_float_mcap": round(total_seal / total_float_cap, 6) if total_float_cap > 0 else 0.0,
        "previous_sample_count": previous_sample_count,
        "theme_promoted_count": promoted_count,
        "theme_promotion_rate_pct": promotion_rate_pct,
        "theme_avg_next_day_premium_pct": avg_premium,
        "theme_high_board_negative_count": high_negative_count,
        "consensus_source": "industry_fallback",
    }


def score_heat(metrics: dict[str, Any]) -> tuple[float, str]:
    count = metrics["limit_up_count"]
    if count >= 8:
        return 25, "题材内涨停数>=8，热度充分扩散"
    if count >= 5:
        return 20, "题材内涨停数5-7，热度较强"
    if count >= 3:
        return 15, "题材内涨停数3-4，具备局部强度"
    if count == 2:
        return 8, "题材内涨停数为2，仍需观察扩散"
    return 3, "题材内只有1只涨停，属于独苗"


def score_leadership(metrics: dict[str, Any]) -> tuple[float, str]:
    max_boards = metrics["max_consecutive_boards"]
    front_count = metrics["front_row_count"]
    if max_boards >= 3 and front_count >= 2:
        return 20, "有3板及以上高度且10点前前排充足"
    if max_boards >= 2 and metrics["first_board_count"] >= 1:
        return 16, "有2板以上高度且首板补涨存在"
    if max_boards == 1 and front_count >= 2:
        return 12, "以首板为主但前排封板较早"
    if metrics["late_board_ratio"] >= 0.5:
        return 6, "多数涨停偏后排，梯队一般"
    if max_boards >= 1:
        return 8, "有涨停表现但前排梯队不够清晰"
    return 2, "无清晰前排"


def score_limit_quality(metrics: dict[str, Any]) -> tuple[float, str]:
    avg_failed = metrics["avg_failed_open_count"]
    seal_ratio = metrics["seal_amount_to_float_mcap"]
    failed_pool_count = metrics["failed_pool_count"]
    if avg_failed <= 0.5 and seal_ratio >= 0.01:
        score, reason = 15, "开板少且封单/流通市值比例充足"
    elif avg_failed <= 1 and seal_ratio >= 0.005:
        score, reason = 12, "封板质量较好，有一定封单确认"
    elif avg_failed <= 2:
        score, reason = 8, "存在分歧但最终封住"
    else:
        score, reason = 4, "开板次数偏多，封板稳定性不足"

    if failed_pool_count > 0:
        score = max(score - 2, 1)
        reason += "；同题材存在炸板样本"
    return score, reason


def score_continuity(metrics: dict[str, Any]) -> tuple[float, str]:
    sample_count = metrics["previous_sample_count"]
    if sample_count == 0:
        return 10, "没有昨日同题材反馈样本，按中性分处理"
    promotion_rate = metrics["theme_promotion_rate_pct"] or 0.0
    avg_premium = metrics["theme_avg_next_day_premium_pct"]
    high_negative = metrics["theme_high_board_negative_count"]
    if high_negative > 0:
        return 1, "昨日同题材高位股出现明显负反馈"
    if promotion_rate >= 40 and avg_premium is not None and avg_premium >= 3:
        return 20, "晋级率>=40%且平均溢价>=3%"
    if promotion_rate >= 25 or (avg_premium is not None and avg_premium > 0):
        return 15, "晋级率或平均溢价仍为正向"
    if avg_premium is not None and avg_premium >= -1:
        return 10, "反馈偏弱但未明显转负"
    return 5, "晋级率低且平均溢价偏弱"


def score_capacity(metrics: dict[str, Any]) -> tuple[float, str]:
    total_amount = metrics["total_amount_yuan"]
    median_amount = metrics["median_amount_yuan"]
    if total_amount >= 20_000_000_000 or median_amount >= 1_000_000_000:
        return 10, "题材成交额充足，具备容量"
    if total_amount >= 8_000_000_000 or median_amount >= 500_000_000:
        return 8, "题材成交额较好，可支持短线参与"
    if total_amount >= 2_000_000_000:
        return 5, "题材容量一般"
    return 2, "成交额偏小，容量不足"


def score_consensus(metrics: dict[str, Any]) -> tuple[float, str]:
    return 5, "第一版仅使用行业字段聚合，题材一致性按中性偏保守处理"


def regime_thresholds(regime: str) -> tuple[float, float]:
    thresholds = {
        "主升": (70, 55),
        "修复": (75, 60),
        "混沌": (82, 65),
        "退潮": (101, 70),
        "冰点": (101, 75),
    }
    return thresholds.get(regime, (82, 65))


def group_by_theme(rows: list[dict[str, Any]]) -> dict[str, list[dict[str, Any]]]:
    grouped: dict[str, list[dict[str, Any]]] = {}
    for row in rows:
        theme_name = str(row.get("industry") or "未分类").strip() or "未分类"
        grouped.setdefault(theme_name, []).append(row)
    return grouped


def group_by_previous_theme(rows: list[dict[str, Any]]) -> dict[str, list[dict[str, Any]]]:
    grouped: dict[str, list[dict[str, Any]]] = {}
    for row in rows:
        if not is_main_board_10cm(row_code(row), row_name(row)):
            continue
        theme_name = str(row.get("previous_industry") or "未分类").strip() or "未分类"
        grouped.setdefault(theme_name, []).append(row)
    return grouped


def is_main_board_10cm(code: str, name: str) -> bool:
    if not code or len(code) != 6:
        return False
    upper_name = name.upper()
    if "ST" in upper_name or "PT" in upper_name or "退" in name:
        return False
    return code.startswith(("000", "001", "002", "003", "600", "601", "603", "605"))


def row_code(row: dict[str, Any]) -> str:
    value = row.get("code") or row.get("current_code") or ""
    return str(value).strip().zfill(6)[-6:] if value not in (None, "") else ""


def row_name(row: dict[str, Any]) -> str:
    return str(row.get("name") or row.get("current_name") or "")


def to_float(value: Any) -> float | None:
    if value in (None, "", "-", "None"):
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def to_int(value: Any) -> int:
    number = to_float(value)
    return int(number or 0)


def parse_bool(value: Any) -> bool:
    if isinstance(value, bool):
        return value
    return str(value).strip().lower() in {"true", "1", "yes", "y"}


def format_hhmmss(value: Any) -> str:
    if value in (None, "", "-"):
        return ""
    text = str(value)
    if "." in text:
        text = text.split(".", 1)[0]
    return text.zfill(6)


def time_as_int(value: str) -> int:
    if not value:
        return 240000
    try:
        return int(value)
    except ValueError:
        return 240000


def merge_risk_flags(*groups: list[str]) -> list[str]:
    result = []
    for group in groups:
        for flag in group:
            if flag and flag not in result:
                result.append(flag)
    return result
