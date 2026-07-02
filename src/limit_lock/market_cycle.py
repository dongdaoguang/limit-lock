"""Market cycle scoring for the limit-up trading workflow."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from .contracts import ModuleResult


@dataclass(frozen=True)
class MarketBreadthInput:
    """Daily market breadth data used to judge the emotional cycle."""

    trade_date: str
    limit_up_count: int
    limit_down_count: int
    failed_limit_up_count: int
    highest_consecutive_boards: int
    avg_next_day_premium_pct: float | None = None
    promotion_rate_pct: float | None = None
    advancers: int | None = None
    decliners: int | None = None
    market_turnover_yi: float | None = None
    previous_market_turnover_yi: float | None = None
    index_change_pct: float | None = None
    high_board_negative_count: int = 0
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class MarketCycleResult(ModuleResult):
    """Market cycle result with typed fields for downstream modules."""

    regime: str = "混沌"
    attack_level: str = "轻仓试错"
    allow_trade: bool = False
    max_position_pct: float = 0.0
    blocked_reasons: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        data = super().to_dict()
        data.update(
            {
                "regime": self.regime,
                "attack_level": self.attack_level,
                "allow_trade": self.allow_trade,
                "max_position_pct": self.max_position_pct,
                "blocked_reasons": self.blocked_reasons,
            }
        )
        return data


class MarketCycleAnalyzer:
    """Score market emotion and produce a downstream-ready context."""

    module_name = "market_cycle"

    def analyze(self, data: MarketBreadthInput) -> MarketCycleResult:
        signals = self._build_signals(data)
        component_scores = self._score_components(signals)
        score = round(sum(component_scores.values()), 2)
        risk_flags = self._risk_flags(signals)
        regime = self._classify_regime(score, risk_flags)
        attack_level, max_position_pct, allow_trade = self._trade_policy(regime, risk_flags)
        blocked_reasons = self._blocked_reasons(regime, risk_flags, allow_trade)
        status = self._status(allow_trade, regime)
        summary = self._summary(regime, attack_level, score, risk_flags)

        next_context = {
            "trade_date": data.trade_date,
            "market_regime": regime,
            "market_score": score,
            "attack_level": attack_level,
            "allow_trade": allow_trade,
            "max_position_pct": max_position_pct,
            "risk_flags": risk_flags,
            "blocked_reasons": blocked_reasons,
            "data_quality": data.metadata.get("data_quality", {}),
            "preferred_next_modules": ["intraday_candidates"] if allow_trade else [],
        }

        return MarketCycleResult(
            module=self.module_name,
            trade_date=data.trade_date,
            status=status,
            score=score,
            summary=summary,
            signals={**signals, "component_scores": component_scores},
            risk_flags=risk_flags,
            next_context=next_context,
            regime=regime,
            attack_level=attack_level,
            allow_trade=allow_trade,
            max_position_pct=max_position_pct,
            blocked_reasons=blocked_reasons,
        )

    def _build_signals(self, data: MarketBreadthInput) -> dict[str, Any]:
        total_attempts = data.limit_up_count + data.failed_limit_up_count
        failed_rate_pct = (
            data.failed_limit_up_count / total_attempts * 100 if total_attempts > 0 else 0.0
        )

        breadth_ratio = None
        if data.advancers is not None and data.decliners is not None:
            total = data.advancers + data.decliners
            breadth_ratio = data.advancers / total if total > 0 else None

        turnover_change_pct = None
        if data.market_turnover_yi and data.previous_market_turnover_yi:
            if data.previous_market_turnover_yi > 0:
                turnover_change_pct = (
                    data.market_turnover_yi / data.previous_market_turnover_yi - 1
                ) * 100

        return {
            "limit_up_count": data.limit_up_count,
            "limit_down_count": data.limit_down_count,
            "failed_limit_up_count": data.failed_limit_up_count,
            "failed_rate_pct": round(failed_rate_pct, 2),
            "highest_consecutive_boards": data.highest_consecutive_boards,
            "avg_next_day_premium_pct": data.avg_next_day_premium_pct,
            "promotion_rate_pct": data.promotion_rate_pct,
            "breadth_ratio": round(breadth_ratio, 4) if breadth_ratio is not None else None,
            "market_turnover_yi": data.market_turnover_yi,
            "turnover_change_pct": (
                round(turnover_change_pct, 2) if turnover_change_pct is not None else None
            ),
            "index_change_pct": data.index_change_pct,
            "high_board_negative_count": data.high_board_negative_count,
            "metadata": data.metadata,
        }

    def _score_components(self, signals: dict[str, Any]) -> dict[str, float]:
        return {
            "limit_up_heat": self._score_limit_up_heat(signals["limit_up_count"]),
            "risk_pressure": self._score_risk_pressure(
                signals["limit_down_count"],
                signals["failed_rate_pct"],
                signals["high_board_negative_count"],
            ),
            "height": self._score_height(signals["highest_consecutive_boards"]),
            "premium": self._score_premium(signals["avg_next_day_premium_pct"]),
            "breadth": self._score_breadth(signals["breadth_ratio"]),
            "turnover": self._score_turnover(signals["turnover_change_pct"]),
            "index": self._score_index(signals["index_change_pct"]),
        }

    @staticmethod
    def _score_limit_up_heat(limit_up_count: int) -> float:
        if limit_up_count >= 90:
            return 20
        if limit_up_count >= 65:
            return 17
        if limit_up_count >= 45:
            return 14
        if limit_up_count >= 30:
            return 10
        if limit_up_count >= 15:
            return 6
        return 2

    @staticmethod
    def _score_risk_pressure(
        limit_down_count: int, failed_rate_pct: float, high_board_negative_count: int
    ) -> float:
        score = 20
        if limit_down_count >= 20:
            score -= 10
        elif limit_down_count >= 10:
            score -= 7
        elif limit_down_count >= 5:
            score -= 4

        if failed_rate_pct >= 45:
            score -= 8
        elif failed_rate_pct >= 35:
            score -= 6
        elif failed_rate_pct >= 25:
            score -= 3

        if high_board_negative_count >= 5:
            score -= 5
        elif high_board_negative_count >= 3:
            score -= 3
        elif high_board_negative_count >= 1:
            score -= 1

        return max(score, 0)

    @staticmethod
    def _score_height(highest_consecutive_boards: int) -> float:
        if highest_consecutive_boards >= 7:
            return 15
        if highest_consecutive_boards >= 5:
            return 13
        if highest_consecutive_boards >= 4:
            return 10
        if highest_consecutive_boards >= 3:
            return 7
        if highest_consecutive_boards >= 2:
            return 4
        return 1

    @staticmethod
    def _score_premium(avg_next_day_premium_pct: float | None) -> float:
        if avg_next_day_premium_pct is None:
            return 7
        if avg_next_day_premium_pct >= 4:
            return 15
        if avg_next_day_premium_pct >= 2:
            return 12
        if avg_next_day_premium_pct >= 0:
            return 9
        if avg_next_day_premium_pct >= -2:
            return 5
        return 1

    @staticmethod
    def _score_breadth(breadth_ratio: float | None) -> float:
        if breadth_ratio is None:
            return 5
        if breadth_ratio >= 0.65:
            return 10
        if breadth_ratio >= 0.55:
            return 8
        if breadth_ratio >= 0.45:
            return 6
        if breadth_ratio >= 0.35:
            return 3
        return 1

    @staticmethod
    def _score_turnover(turnover_change_pct: float | None) -> float:
        if turnover_change_pct is None:
            return 5
        if turnover_change_pct >= 15:
            return 10
        if turnover_change_pct >= 5:
            return 8
        if turnover_change_pct >= -5:
            return 6
        if turnover_change_pct >= -15:
            return 3
        return 1

    @staticmethod
    def _score_index(index_change_pct: float | None) -> float:
        if index_change_pct is None:
            return 5
        if index_change_pct >= 1.5:
            return 10
        if index_change_pct >= 0.3:
            return 8
        if index_change_pct >= -0.5:
            return 6
        if index_change_pct >= -1.5:
            return 3
        return 1

    @staticmethod
    def _risk_flags(signals: dict[str, Any]) -> list[str]:
        flags = []
        if signals["limit_down_count"] >= 10:
            flags.append("跌停家数偏高")
        if signals["failed_rate_pct"] >= 35:
            flags.append("炸板率偏高")
        if signals["promotion_rate_pct"] is not None:
            if signals["promotion_rate_pct"] < 25:
                flags.append("晋级率偏低")
        if signals["avg_next_day_premium_pct"] is not None:
            if signals["avg_next_day_premium_pct"] < -2:
                flags.append("昨日涨停负溢价")
        if signals["turnover_change_pct"] is not None:
            if signals["turnover_change_pct"] < -15:
                flags.append("成交额明显萎缩")
        if signals["high_board_negative_count"] >= 3:
            flags.append("高位股负反馈")
        if signals["index_change_pct"] is not None:
            if signals["index_change_pct"] <= -1.5:
                flags.append("指数大跌")
        return flags

    @staticmethod
    def _classify_regime(score: float, risk_flags: list[str]) -> str:
        severe_flags = {"昨日涨停负溢价", "高位股负反馈", "指数大跌"}
        severe_count = len(severe_flags.intersection(risk_flags))
        if score >= 78 and severe_count == 0:
            return "主升"
        if score >= 62 and severe_count <= 1:
            return "修复"
        if score >= 45:
            return "混沌"
        if score >= 30:
            return "退潮"
        return "冰点"

    @staticmethod
    def _trade_policy(regime: str, risk_flags: list[str]) -> tuple[str, float, bool]:
        if regime == "主升":
            return "积极出手", 0.2, True
        if regime == "修复":
            return "标准出手", 0.15, True
        if regime == "混沌":
            if len(risk_flags) >= 3:
                return "防守", 0.0, False
            return "轻仓试错", 0.08, True
        if regime == "退潮":
            return "防守", 0.0, False
        return "空仓", 0.0, False

    @staticmethod
    def _blocked_reasons(regime: str, risk_flags: list[str], allow_trade: bool) -> list[str]:
        if allow_trade:
            return []
        reasons = []
        if regime in {"冰点", "退潮"}:
            reasons.append(f"市场处于{regime}期")
        reasons.extend(risk_flags)
        return reasons

    @staticmethod
    def _status(allow_trade: bool, regime: str) -> str:
        if allow_trade and regime in {"主升", "修复"}:
            return "pass"
        if allow_trade:
            return "watch"
        return "block"

    @staticmethod
    def _summary(regime: str, attack_level: str, score: float, risk_flags: list[str]) -> str:
        risk_text = "，风险：" + "、".join(risk_flags) if risk_flags else "，风险可控"
        return f"市场周期为{regime}，评分{score:.1f}，建议{attack_level}{risk_text}。"
