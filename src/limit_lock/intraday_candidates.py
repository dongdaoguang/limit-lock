"""Candidate stock pool scoring for the limit-up trading workflow."""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any

from .contracts import ModuleResult


@dataclass(frozen=True)
class IntradayCandidatesInput:
    """Inputs required to build the next-day candidate stock pool."""

    trade_date: str
    market_context: dict[str, Any]
    theme_context: dict[str, Any]
    limit_up_rows: list[dict[str, Any]]
    previous_feedback_rows: list[dict[str, Any]] = field(default_factory=list)
    failed_limit_up_rows: list[dict[str, Any]] = field(default_factory=list)
    limit_down_rows: list[dict[str, Any]] = field(default_factory=list)
    limit_down_detected_rows: list[dict[str, Any]] = field(default_factory=list)
    market_breadth_rows: list[dict[str, Any]] = field(default_factory=list)
    kline_analysis_by_code: dict[str, dict[str, Any]] = field(default_factory=dict)
    use_kline_score: bool = True
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class IntradayCandidatesResult(ModuleResult):
    """Candidate pool result with core, watch, and blocked buckets."""

    candidates: list[dict[str, Any]] = field(default_factory=list)
    core_candidates: list[dict[str, Any]] = field(default_factory=list)
    watch_candidates: list[dict[str, Any]] = field(default_factory=list)
    blocked_candidates: list[dict[str, Any]] = field(default_factory=list)
    candidate_by_code: dict[str, dict[str, Any]] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        data = super().to_dict()
        data.update(
            {
                "candidates": self.candidates,
                "core_candidates": self.core_candidates,
                "watch_candidates": self.watch_candidates,
                "blocked_candidates": self.blocked_candidates,
                "candidate_by_code": self.candidate_by_code,
            }
        )
        return data


class IntradayCandidatesAnalyzer:
    """Build next-day candidate stocks using market, limit-board, group, and K-line context."""

    module_name = "intraday_candidates"

    def analyze(self, data: IntradayCandidatesInput) -> IntradayCandidatesResult:
        market_context = data.market_context or {}
        theme_by_name = build_limit_up_group_map(data.limit_up_rows)
        theme_by_code = build_theme_by_code(theme_by_name)
        failed_by_code = group_by_code(data.failed_limit_up_rows)
        limit_down_by_theme = group_limit_down_by_theme(data.limit_down_rows)
        market_allow_trade = bool(market_context.get("allow_trade", False))

        candidates = []
        for row in data.limit_up_rows:
            code = normalize_code(row.get("code"))
            name = row_name(row)
            theme_name = str(row.get("industry") or "未分类").strip() or "未分类"
            theme = theme_by_code.get(code) or theme_by_name.get(theme_name) or build_unknown_theme(theme_name)
            kline = data.kline_analysis_by_code.get(code, {})
            candidate = build_candidate(
                data.trade_date,
                row,
                theme,
                kline,
                market_context,
                failed_by_code.get(code, []),
                limit_down_by_theme.get(theme_name, []),
                market_allow_trade,
                use_kline_score=data.use_kline_score,
            )
            if code and name:
                candidates.append(candidate)

        candidates.sort(key=lambda item: (-item["candidate_score"], status_order(item["candidate_status"]), item["code"]))
        for rank, candidate in enumerate(candidates, start=1):
            candidate["candidate_rank"] = rank

        core_candidates = [item for item in candidates if item["candidate_status"] == "core"]
        watch_candidates = [item for item in candidates if item["candidate_status"] == "watch"]
        blocked_candidates = [item for item in candidates if item["candidate_status"] == "blocked"]
        candidate_by_code = {item["code"]: item for item in candidates}
        status = result_status(core_candidates, watch_candidates, market_allow_trade)
        top = candidates[0] if candidates else {}
        risk_flags = result_risk_flags(market_context, candidates)
        core_codes = [item["code"] for item in core_candidates]

        next_context = {
            "trade_date": data.trade_date,
            "allow_trade": bool(core_candidates) and market_allow_trade,
            "candidate_count": len(candidates),
            "core_candidate_count": len(core_candidates),
            "watch_candidate_count": len(watch_candidates),
            "blocked_candidate_count": len(blocked_candidates),
            "candidate_codes": [item["code"] for item in candidates if item["candidate_status"] != "blocked"],
            "core_candidate_codes": core_codes,
            "candidate_by_code": candidate_by_code,
            "max_position_pct": market_context.get("max_position_pct", 0.0),
            "market_regime": market_context.get("market_regime"),
            "attack_level": market_context.get("attack_level"),
            "preferred_next_modules": ["auction_decision"] if core_candidates else [],
        }

        return IntradayCandidatesResult(
            module=self.module_name,
            trade_date=data.trade_date,
            status=status,
            score=float(top.get("candidate_score") or 0.0),
            summary=summary(candidates, core_candidates, watch_candidates),
            signals={
                "market_context": market_context,
                "stock_group_context": {
                    "groups": list(theme_by_name.values()),
                    "source": "limit_up_pool_industry",
                },
                "candidate_count": len(candidates),
                "core_candidate_count": len(core_candidates),
                "watch_candidate_count": len(watch_candidates),
                "blocked_candidate_count": len(blocked_candidates),
                "kline_analyzed_count": sum(1 for item in candidates if item.get("kline_analysis_available")),
                "use_kline_score": data.use_kline_score,
                "top_candidate": top,
                "candidates": candidates,
            },
            risk_flags=risk_flags,
            next_context=next_context,
            candidates=candidates,
            core_candidates=core_candidates,
            watch_candidates=watch_candidates,
            blocked_candidates=blocked_candidates,
            candidate_by_code=candidate_by_code,
        )


def build_candidate(
    trade_date: str,
    row: dict[str, Any],
    theme: dict[str, Any],
    kline: dict[str, Any],
    market_context: dict[str, Any],
    failed_rows: list[dict[str, Any]],
    theme_limit_down_rows: list[dict[str, Any]],
    market_allow_trade: bool,
    use_kline_score: bool = True,
) -> dict[str, Any]:
    code = normalize_code(row.get("code"))
    name = row_name(row)
    metrics = build_stock_metrics(row, theme, failed_rows, theme_limit_down_rows)
    role = classify_stock_role(metrics, theme)
    component_scores, score_reasons = score_preliminary_components(metrics, role, theme, market_context)
    preliminary_risk_flags, risk_penalty, risk_reason = score_preliminary_risk(
        metrics, role, theme, market_context, market_allow_trade
    )
    component_scores["preliminary_risk_penalty"] = risk_penalty
    score_reasons["preliminary_risk_penalty"] = risk_reason
    preliminary_score = clamp(sum(component_scores.values()), 0.0, 100.0)

    kline_available = bool(kline)
    kline_score = to_float(kline.get("kline_score"))
    if kline_score is None:
        if use_kline_score:
            kline_score = 0.0
            preliminary_risk_flags.append("K线数据缺失")
        else:
            kline_score = None
    if use_kline_score:
        candidate_score = round(preliminary_score * 0.55 + (kline_score or 0.0) * 0.45, 2)
    else:
        candidate_score = round(preliminary_score, 2)
    risk_flags = merge_unique(preliminary_risk_flags, list(kline.get("risk_flags") or []), list(theme.get("risk_flags") or []))
    probabilities = map_probabilities(candidate_score, role, kline, market_context)
    candidate_status = classify_candidate_status(
        candidate_score,
        role,
        theme,
        kline,
        risk_flags,
        market_context,
        market_allow_trade,
        use_kline_score=use_kline_score,
    )
    conditions = build_auction_watch_conditions(role, theme, kline, risk_flags)

    return {
        "trade_date": trade_date,
        "candidate_rank": 0,
        "candidate_status": candidate_status,
        "code": code,
        "name": name,
        "theme_name": theme.get("theme_name") or metrics["theme_name"],
        "theme_rank": theme.get("rank"),
        "theme_status": theme.get("status"),
        "theme_score": theme.get("score"),
        "preliminary_score": round(preliminary_score, 2),
        "kline_analysis_available": kline_available,
        "kline_score": round(kline_score, 2) if kline_score is not None else None,
        "candidate_score": candidate_score,
        "touch_limit_probability": probabilities["touch_limit_probability"],
        "close_limit_probability": probabilities["close_limit_probability"],
        "promotion_probability": probabilities["promotion_probability"],
        "stock_role": role,
        "stock_stage": kline.get("cycle_phase") or ("unknown" if use_kline_score else "pending_kline_review"),
        "kline_cycle_phase": kline.get("cycle_phase") or ("unknown" if use_kline_score else "pending_kline_review"),
        "trend_structure": kline.get("trend_structure") or "",
        "volume_price_state": kline.get("volume_price_state") or "",
        "price_position_state": kline.get("price_position_state") or "",
        "limit_memory_state": kline.get("limit_memory_state") or "",
        "consecutive_boards": metrics["consecutive_boards"],
        "first_limit_time": metrics["first_limit_time"],
        "last_limit_time": metrics["last_limit_time"],
        "failed_open_count": metrics["failed_open_count"],
        "seal_amount_yuan": metrics["seal_amount_yuan"],
        "seal_amount_to_float_mcap": metrics["seal_amount_to_float_mcap"],
        "turnover_pct": metrics["turnover_pct"],
        "amount_yuan": metrics["amount_yuan"],
        "float_market_cap_yuan": metrics["float_market_cap_yuan"],
        "relative_theme_position": metrics["relative_theme_position"],
        "component_scores": component_scores,
        "market_context_score": component_scores.get("market_context"),
        "theme_context_score": component_scores.get("theme_context"),
        "stock_position_score": component_scores.get("stock_position"),
        "limit_quality_score": component_scores.get("limit_quality"),
        "preliminary_risk_penalty": component_scores.get("preliminary_risk_penalty"),
        "kline_component_scores": kline.get("component_scores", {}),
        "kline_probability_estimates": kline.get("probability_estimates", {}),
        "kline_probability_caps": kline.get("probability_caps", {}),
        "metrics": metrics,
        "risk_flags": risk_flags,
        "score_reasons": score_reasons,
        "auction_watch_conditions": conditions,
    }


def build_stock_metrics(
    row: dict[str, Any],
    theme: dict[str, Any],
    failed_rows: list[dict[str, Any]],
    theme_limit_down_rows: list[dict[str, Any]],
) -> dict[str, Any]:
    code = normalize_code(row.get("code"))
    theme_metrics = theme.get("metrics", {})
    first_time = format_hhmmss(row.get("first_limit_time"))
    last_time = format_hhmmss(row.get("last_limit_time"))
    seal_amount = to_float(row.get("seal_amount_yuan")) or 0.0
    float_mcap = to_float(row.get("float_market_cap_yuan")) or 0.0
    amount = to_float(row.get("amount_yuan")) or 0.0
    turnover = to_float(row.get("turnover_pct")) or 0.0
    consecutive_boards = to_int(row.get("consecutive_boards"))
    failed_open_count = to_float(row.get("failed_open_count")) or 0.0
    member_codes = [normalize_code(value) for value in theme.get("member_codes", [])]
    theme_size = len([value for value in member_codes if value])
    theme_time_rank = member_codes.index(code) + 1 if code in member_codes else theme_size + 1
    theme_max_boards = to_int(theme_metrics.get("max_consecutive_boards"))

    return {
        "code": code,
        "name": row_name(row),
        "theme_name": str(row.get("industry") or "未分类").strip() or "未分类",
        "theme_size": theme_size,
        "theme_time_rank": theme_time_rank,
        "theme_max_boards": theme_max_boards,
        "consecutive_boards": consecutive_boards,
        "first_limit_time": first_time,
        "last_limit_time": last_time,
        "first_limit_time_int": time_as_int(first_time),
        "last_limit_time_int": time_as_int(last_time),
        "failed_open_count": failed_open_count,
        "seal_amount_yuan": seal_amount,
        "float_market_cap_yuan": float_mcap,
        "total_market_cap_yuan": to_float(row.get("total_market_cap_yuan")) or 0.0,
        "amount_yuan": amount,
        "turnover_pct": turnover,
        "seal_amount_to_float_mcap": round(seal_amount / float_mcap, 6) if float_mcap else 0.0,
        "relative_theme_position": round(theme_time_rank / theme_size, 4) if theme_size else 1.0,
        "theme_limit_down_count": len(theme_limit_down_rows),
        "failed_pool_count": len(failed_rows),
        "latest_price": to_float(row.get("latest_price")) or 0.0,
    }


def classify_stock_role(metrics: dict[str, Any], theme: dict[str, Any]) -> str:
    first_time = metrics["first_limit_time_int"]
    boards = metrics["consecutive_boards"]
    max_boards = metrics["theme_max_boards"]
    rank = metrics["theme_time_rank"]
    amount = metrics["amount_yuan"]
    float_mcap = metrics["float_market_cap_yuan"]
    turnover = metrics["turnover_pct"]
    failed = metrics["failed_open_count"]

    if boards >= max_boards and rank <= 2 and first_time <= 100000:
        return "theme_leader"
    if boards >= 3 and boards >= max_boards:
        return "height_leader"
    if first_time <= 100000 and rank <= 3:
        return "front_runner"
    if amount >= 1_000_000_000 and float_mcap >= 8_000_000_000:
        return "capacity_core"
    if boards <= 2 and first_time <= 103000 and failed <= 2:
        return "promotion_candidate"
    if failed >= 2:
        return "risk_repair"
    if turnover <= 1.0 and first_time <= 93500:
        return "inaccessible_board"
    if rank > max(3, math.ceil(metrics["theme_size"] * 0.5)) or first_time >= 103000:
        return "back_row"
    return "replacement"


def score_preliminary_components(
    metrics: dict[str, Any],
    role: str,
    theme: dict[str, Any],
    market_context: dict[str, Any],
) -> tuple[dict[str, float], dict[str, str]]:
    market_score, market_reason = score_market_context(market_context)
    theme_score, theme_reason = score_theme_context(theme)
    position_score, position_reason = score_stock_position(role)
    quality_score, quality_reason = score_limit_quality(metrics, role)
    return (
        {
            "market_context": market_score,
            "theme_context": theme_score,
            "stock_position": position_score,
            "limit_quality": quality_score,
        },
        {
            "market_context": market_reason,
            "theme_context": theme_reason,
            "stock_position": position_reason,
            "limit_quality": quality_reason,
        },
    )


def score_market_context(market_context: dict[str, Any]) -> tuple[float, str]:
    if not market_context.get("allow_trade", False):
        return 0, "市场周期不允许交易"
    regime = str(market_context.get("market_regime") or "混沌")
    attack = str(market_context.get("attack_level") or "")
    if regime == "主升" and attack == "积极出手":
        score = 20
    elif regime == "主升" or attack == "标准出手":
        score = 17
    elif regime == "修复":
        score = 15
    elif regime == "混沌":
        score = 10
    elif regime == "退潮":
        score = 4
    else:
        score = 2
    penalties = {"晋级率偏低": 2, "炸板率偏高": 3, "昨日涨停负溢价": 4, "高位股负反馈": 5}
    for flag, penalty in penalties.items():
        if flag in (market_context.get("risk_flags") or []):
            score -= penalty
    return max(score, 0), f"市场周期={regime}，攻击强度={attack}"


def score_theme_context(theme: dict[str, Any]) -> tuple[float, str]:
    status = str(theme.get("status") or "active")
    rank = to_int(theme.get("rank"))
    score_value = to_float(theme.get("score")) or 0.0
    if status == "active" and rank == 1 and score_value >= 80:
        score = 30
    elif status == "active" and 1 <= rank <= 3:
        score = 26
    elif status == "active":
        score = 22
    else:
        score = 12
    penalties = {"同方向独苗": 4, "后排为主": 2, "炸板偏多": 3, "高位负反馈": 6}
    for flag, penalty in penalties.items():
        if flag in (theme.get("risk_flags") or []):
            score -= penalty
    return max(score, 0), f"所属方向={theme.get('theme_name')}，同方向强度排名={rank}，状态={status}"


def score_stock_position(role: str) -> tuple[float, str]:
    scores = {
        "theme_leader": (25, "题材龙头或最高辨识度前排"),
        "height_leader": (23, "题材或市场高度板"),
        "front_runner": (20, "封板较早的前排先锋"),
        "capacity_core": (17, "容量中军，代表题材强度"),
        "promotion_candidate": (16, "首板或二板晋级候选"),
        "replacement": (10, "补涨或中后排扩散"),
        "risk_repair": (8, "分歧修复，需次日弱转强确认"),
        "back_row": (4, "后排股，不适合作为核心打板候选"),
        "inaccessible_board": (10, "一字或秒板强度高但买入可达性差"),
    }
    return scores.get(role, (8, "个股地位不清晰"))


def score_limit_quality(metrics: dict[str, Any], role: str) -> tuple[float, str]:
    first_time = metrics["first_limit_time_int"]
    failed = metrics["failed_open_count"]
    seal_ratio = metrics["seal_amount_to_float_mcap"]
    turnover = metrics["turnover_pct"]
    amount = metrics["amount_yuan"]
    if first_time <= 93500 and failed == 0 and seal_ratio >= 0.01:
        score, reason = 25, "9:35前封板、无开板且封单较强"
    elif first_time <= 100000 and failed <= 1 and seal_ratio >= 0.005:
        score, reason = 21, "10点前封板且封单确认较好"
    elif first_time <= 103000 and failed <= 2:
        score, reason = 16, "10:30前封住，有一定分歧但质量可接受"
    elif failed <= 3:
        score, reason = 12, "有分歧回封，需次日确认承接"
    elif first_time >= 143000:
        score, reason = 6, "尾盘封板，主动性偏弱"
    else:
        score, reason = 1, "封单弱或反复开板，封板质量差"

    if turnover < 1.0 and role not in {"theme_leader", "height_leader"}:
        score -= 2
        reason += "；换手过低，买入可达性差"
    if turnover > 35 and role not in {"theme_leader", "height_leader", "capacity_core"}:
        score -= 3
        reason += "；换手过高，筹码分歧较大"
    if amount < 100_000_000:
        score -= 2
        reason += "；成交额不足"
    return max(score, 0), reason


def score_preliminary_risk(
    metrics: dict[str, Any],
    role: str,
    theme: dict[str, Any],
    market_context: dict[str, Any],
    market_allow_trade: bool,
) -> tuple[list[str], float, str]:
    flags = []
    penalty = 0.0
    if not is_main_board_10cm(metrics["code"], metrics["name"]):
        flags.append("非主板10cm")
        penalty -= 20
    if not market_allow_trade:
        flags.append("市场阻断")
        penalty -= 8
    if "高位股负反馈" in (market_context.get("risk_flags") or []):
        flags.append("市场高位负反馈")
        penalty -= 8
    if "高位负反馈" in (theme.get("risk_flags") or []):
        flags.append("题材负反馈")
        penalty -= 8
    if role == "back_row":
        flags.append("后排股")
    if role == "inaccessible_board":
        flags.append("买入可达性差")
        penalty -= 3
    if metrics["first_limit_time_int"] >= 143000:
        flags.append("尾盘板")
        penalty -= 6
    if metrics["failed_open_count"] >= 4:
        flags.append("炸板偏多")
        penalty -= 6
    elif metrics["failed_open_count"] >= 3:
        flags.append("炸板偏多")
        penalty -= 4
    if metrics["seal_amount_to_float_mcap"] < 0.002:
        flags.append("封单偏弱")
        penalty -= 5
    if "炸板偏多" in (theme.get("risk_flags") or []):
        penalty -= 4
    if metrics["amount_yuan"] < 100_000_000 or metrics["float_market_cap_yuan"] < 2_000_000_000:
        flags.append("流动性不足")
        penalty -= 4
    if metrics["turnover_pct"] >= 45:
        flags.append("筹码分歧过大")
        penalty -= 4
    if metrics["theme_limit_down_count"] > 0:
        flags.append("题材负反馈")
        penalty -= 4
    penalty = max(penalty, -20)
    flags = merge_unique(flags)
    return flags, penalty, "；".join(flags) if flags else "未发现显著初筛风险"


def map_probabilities(candidate_score: float, role: str, kline: dict[str, Any], market_context: dict[str, Any]) -> dict[str, float]:
    close_prob = 4.0 + 56.0 / (1.0 + math.exp(-(candidate_score - 75.0) / 8.5))
    touch_prob = close_prob + 10.0
    promotion_prob = close_prob
    regime = str(market_context.get("market_regime") or "混沌")
    regime_adj = {"主升": 5, "修复": 0, "混沌": -5, "退潮": -12, "冰点": -15}.get(regime, -5)
    close_prob += regime_adj
    touch_prob += regime_adj * 0.6
    promotion_prob += regime_adj
    role_adj = {
        "theme_leader": 5,
        "front_runner": 3,
        "promotion_candidate": 2,
        "capacity_core": -2,
        "replacement": -4,
        "back_row": -8,
        "risk_repair": -5,
        "inaccessible_board": -4,
    }.get(role, 0)
    close_prob += role_adj
    promotion_prob += role_adj
    cycle = str(kline.get("cycle_phase") or "")
    cycle_adj = {
        "base_breakout": 5,
        "launch_confirm": 5,
        "main_rising": 3,
        "healthy_divergence": 1,
        "acceleration": -2,
        "high_extension": -6,
        "rebound_only": -8,
        "downtrend_noise": -12,
        "exhaustion": -18,
    }.get(cycle, 0)
    close_prob += cycle_adj
    promotion_prob += cycle_adj
    kline_score = to_float(kline.get("kline_score")) or 0.0
    if kline_score >= 85:
        close_prob += 4
    elif kline_score >= 75:
        close_prob += 2
    elif kline_score < 45:
        close_prob -= 12
    elif kline_score < 55:
        close_prob -= 6

    cap = probability_cap_from_kline(kline)
    if cap is not None:
        close_prob = min(close_prob, cap)
    if cycle == "exhaustion":
        close_prob = min(close_prob, 18)
    if cycle == "downtrend_noise":
        close_prob = min(close_prob, 15)
    if kline_score < 45:
        close_prob = min(close_prob, 20)

    close_prob = clamp(close_prob, 1.0, 65.0)
    touch_prob = clamp(max(touch_prob, close_prob + 3.0), 3.0, 80.0)
    promotion_prob = clamp(min(promotion_prob, close_prob + 5.0), 1.0, 65.0)
    return {
        "touch_limit_probability": round(touch_prob, 2),
        "close_limit_probability": round(close_prob, 2),
        "promotion_probability": round(promotion_prob, 2),
    }


def probability_cap_from_kline(kline: dict[str, Any]) -> float | None:
    caps = kline.get("probability_caps") or {}
    cap = caps.get("close_limit_probability_cap_pct")
    return to_float(cap)


def classify_candidate_status(
    candidate_score: float,
    role: str,
    theme: dict[str, Any],
    kline: dict[str, Any],
    risk_flags: list[str],
    market_context: dict[str, Any],
    market_allow_trade: bool,
    use_kline_score: bool = True,
) -> str:
    if not market_allow_trade:
        return "blocked" if candidate_score < 72 else "watch"
    regime = str(market_context.get("market_regime") or "混沌")
    core_threshold, watch_threshold = candidate_thresholds(regime)
    kline_score = to_float(kline.get("kline_score")) or 0.0
    if use_kline_score and kline_score < 35:
        return "blocked"
    if "非主板10cm" in risk_flags:
        return "blocked"
    if candidate_score < watch_threshold:
        return "blocked"

    max_watch_flags = {"高位衰竭", "趋势未扭转", "尾盘板", "题材负反馈"}
    max_watch = bool(max_watch_flags.intersection(risk_flags))
    if use_kline_score and kline_score < 45:
        max_watch = True
    if role == "back_row" and regime != "主升":
        max_watch = True
    if "炸板偏多" in risk_flags and role != "theme_leader":
        max_watch = True
    if candidate_score >= core_threshold and not max_watch:
        return "core"
    return "watch"


def build_auction_watch_conditions(role: str, theme: dict[str, Any], kline: dict[str, Any], risk_flags: list[str]) -> list[str]:
    conditions = [
        "竞价强度不能明显弱于同方向核心股",
        "同方向前排不能集体低开或出现核按钮",
        "9:20后不能出现明显撤单衰减",
    ]
    if role == "theme_leader":
        conditions.append("同方向龙头应高开或强平开，后排反馈不能明显转弱")
    elif role == "front_runner":
        conditions.append("竞价强度需保持同方向前列，不能被更高辨识度股票卡位")
    elif role == "promotion_candidate":
        conditions.append("首板或二板晋级需要竞价强于同方向平均且有足够竞价金额")
    elif role == "risk_repair":
        conditions.append("只看弱转强，低开无量或撤单明显则放弃")
    elif role == "back_row":
        conditions.append("后排默认不交易，仅观察同方向扩散")
    if kline.get("cycle_phase") == "healthy_divergence":
        conditions.append("分歧后次日必须弱转强确认")
    if "买入可达性差" in risk_flags or role == "inaccessible_board":
        conditions.append("一字或秒板不追缩量一致后的首次大分歧")
    if "高位衰竭" in risk_flags:
        conditions.append("高位衰竭风险存在，仅作风险观察")
    return conditions


def build_limit_up_group_map(rows: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    """Build neutral same-day industry groups from the limit-up pool."""

    grouped: dict[str, list[dict[str, Any]]] = {}
    for row in rows:
        theme_name = str(row.get("industry") or "未分类").strip() or "未分类"
        grouped.setdefault(theme_name, []).append(row)

    ranked_groups = sorted(
        grouped.items(),
        key=lambda item: (
            -len(item[1]),
            -max(to_int(row.get("consecutive_boards")) for row in item[1]),
            item[0],
        ),
    )
    result: dict[str, dict[str, Any]] = {}
    for rank, (theme_name, members) in enumerate(ranked_groups, start=1):
        sorted_members = sorted(
            members,
            key=lambda row: (
                time_as_int(row.get("first_limit_time")),
                -to_int(row.get("consecutive_boards")),
                normalize_code(row.get("code")),
            ),
        )
        member_codes = [normalize_code(row.get("code")) for row in sorted_members if normalize_code(row.get("code"))]
        max_boards = max((to_int(row.get("consecutive_boards")) for row in members), default=0)
        limit_up_count = len(members)
        score = min(100, 45 + limit_up_count * 8 + max_boards * 5)
        risk_flags = ["同方向独苗"] if limit_up_count == 1 else []
        result[theme_name] = {
            "theme_name": theme_name,
            "rank": rank,
            "status": "active",
            "score": score,
            "risk_flags": risk_flags,
            "metrics": {
                "limit_up_count": limit_up_count,
                "max_consecutive_boards": max_boards,
            },
            "member_codes": member_codes,
            "member_names": [row_name(row) for row in sorted_members],
        }
    return result


def build_theme_by_code(theme_by_name: dict[str, dict[str, Any]]) -> dict[str, dict[str, Any]]:
    result = {}
    for theme in theme_by_name.values():
        for code in theme.get("member_codes") or []:
            normalized = normalize_code(code)
            if normalized and normalized not in result:
                result[normalized] = theme
    return result


def build_unknown_theme(theme_name: str) -> dict[str, Any]:
    return {
        "theme_name": theme_name,
        "rank": 999,
        "status": "active",
        "score": 45,
        "risk_flags": [],
        "metrics": {},
        "member_codes": [],
    }


def result_status(core: list[dict[str, Any]], watch: list[dict[str, Any]], market_allow_trade: bool) -> str:
    if core and market_allow_trade:
        return "pass"
    if core or watch:
        return "watch"
    return "block"


def result_risk_flags(market_context: dict[str, Any], candidates: list[dict[str, Any]]) -> list[str]:
    flags = merge_unique(list(market_context.get("risk_flags") or []))
    if not any(item["candidate_status"] == "core" for item in candidates):
        flags.append("无核心候选")
    if sum(1 for item in candidates if item["candidate_status"] == "blocked") > len(candidates) * 0.6 if candidates else False:
        flags.append("大多数候选被阻断")
    return merge_unique(flags)


def summary(candidates: list[dict[str, Any]], core: list[dict[str, Any]], watch: list[dict[str, Any]]) -> str:
    if core:
        top = core[0]
        return (
            f"生成次日候选{len(candidates)}只，其中核心候选{len(core)}只，"
            f"最高为{top['name']}({top['code']})，收盘封板概率{top['close_limit_probability']}%。"
        )
    if watch:
        return f"生成观察候选{len(watch)}只，但暂未出现核心交易候选。"
    return "没有符合条件的次日候选股。"


def candidate_thresholds(regime: str) -> tuple[float, float]:
    thresholds = {
        "主升": (72, 58),
        "修复": (76, 62),
        "混沌": (82, 68),
        "退潮": (101, 72),
        "冰点": (101, 75),
    }
    return thresholds.get(regime, (82, 68))


def group_by_code(rows: list[dict[str, Any]]) -> dict[str, list[dict[str, Any]]]:
    grouped: dict[str, list[dict[str, Any]]] = {}
    for row in rows:
        code = normalize_code(row.get("code") or row.get("current_code"))
        if code:
            grouped.setdefault(code, []).append(row)
    return grouped


def group_limit_down_by_theme(rows: list[dict[str, Any]]) -> dict[str, list[dict[str, Any]]]:
    grouped: dict[str, list[dict[str, Any]]] = {}
    for row in rows:
        theme_name = str(row.get("industry") or "未分类").strip() or "未分类"
        grouped.setdefault(theme_name, []).append(row)
    return grouped


def is_main_board_10cm(code: str, name: str) -> bool:
    if not code or len(code) != 6:
        return False
    upper_name = name.upper()
    if "ST" in upper_name or "PT" in upper_name or "退" in name:
        return False
    return code.startswith(("000", "001", "002", "003", "600", "601", "603", "605"))


def normalize_code(value: Any) -> str:
    if value in (None, ""):
        return ""
    digits = "".join(ch for ch in str(value).strip() if ch.isdigit())
    return digits[-6:].zfill(6) if digits else ""


def row_name(row: dict[str, Any]) -> str:
    return str(row.get("name") or row.get("current_name") or "").strip()


def to_float(value: Any) -> float | None:
    if value in (None, "", "-", "None"):
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def to_int(value: Any) -> int:
    return int(to_float(value) or 0)


def format_hhmmss(value: Any) -> str:
    if value in (None, "", "-"):
        return ""
    text = str(value)
    if "." in text:
        text = text.split(".", 1)[0]
    return text.zfill(6)


def time_as_int(value: Any) -> int:
    text = format_hhmmss(value)
    if not text:
        return 240000
    try:
        return int(text)
    except ValueError:
        return 240000


def clamp(value: float, lower: float, upper: float) -> float:
    return max(lower, min(upper, value))


def merge_unique(*groups: list[Any]) -> list[str]:
    result: list[str] = []
    for group in groups:
        for value in group or []:
            text = str(value)
            if text and text not in result:
                result.append(text)
    return result


def status_order(status: str) -> int:
    return {"core": 0, "watch": 1, "blocked": 2}.get(status, 3)
