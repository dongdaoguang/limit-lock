"""Market cycle scoring for the limit-up trading workflow."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from .contracts import ModuleResult


MACRO_POSITION_LIMITS = {
    "系统熊市期": 0.0,
    "震荡衰退市": 0.15,
    "存量博弈市": 0.40,
    "增量题材牛": 1.00,
}


NORMALIZATION_BOUNDS = {
    "F1_limit_up_rate": (0.0, 0.08),
    "F2_seal_rate": (0.35, 1.0),
    "F3_next_day_premium_pct": (-5.0, 5.0),
    "F4_promotion_rate": (0.0, 0.5),
    "F5_highest_boards": (1.0, 8.0),
    "F6_limit_down_rate": (0.0, 0.01),
    "F7_high_board_negative_count": (0.0, 6.0),
}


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
    macro_total_count: int | None = None
    macro_above_ma20_count: int | None = None
    macro_median_return_pct: float | None = None
    macro_up_count: int | None = None
    macro_down_count: int | None = None
    macro_gz2000_close: float | None = None
    macro_hs300_close: float | None = None
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class MarketCycleResult(ModuleResult):
    """Market cycle result with typed fields for downstream modules."""

    regime: str = "发酵期"
    attack_level: str = "轻仓试错"
    allow_trade: bool = False
    max_position_pct: float = 0.0
    blocked_reasons: list[str] = field(default_factory=list)
    bull_score: float = 0.0
    bear_score: float = 0.0
    delta_score: float = 0.0
    ema_score: float = 0.0
    velocity_score: float = 0.0
    acceleration_score: float = 0.0
    previous_regime: str = "未知"
    static_regime: str = "未知"
    ice_days_count: int = 0
    climax_days_count: int = 0
    macro_regime: str = "存量博弈市"
    macro_score: float = 50.0
    macro_position_limit: float = 0.4
    macro_delta_score: float = 0.0

    def to_dict(self) -> dict[str, Any]:
        data = super().to_dict()
        data.update(
            {
                "regime": self.regime,
                "attack_level": self.attack_level,
                "allow_trade": self.allow_trade,
                "max_position_pct": self.max_position_pct,
                "blocked_reasons": self.blocked_reasons,
                "bull_score": self.bull_score,
                "bear_score": self.bear_score,
                "delta_score": self.delta_score,
                "ema_score": self.ema_score,
                "velocity_score": self.velocity_score,
                "acceleration_score": self.acceleration_score,
                "previous_regime": self.previous_regime,
                "static_regime": self.static_regime,
                "ice_days_count": self.ice_days_count,
                "climax_days_count": self.climax_days_count,
                "macro_regime": self.macro_regime,
                "macro_score": self.macro_score,
                "macro_position_limit": self.macro_position_limit,
                "macro_delta_score": self.macro_delta_score,
            }
        )
        return data


class MarketCycleAnalyzer:
    """Score market emotion and produce a downstream-ready context."""

    module_name = "market_cycle"
    normalization_window = 60

    def analyze(
        self,
        data: MarketBreadthInput,
        history: list[MarketBreadthInput] | None = None,
    ) -> MarketCycleResult:
        signals = self._build_signals(data)
        sentiment = self._calculate_sentiment(data, history or [])
        macro_cycle = self._calculate_macro_cycle(data, history or [])
        signals.update(sentiment["signals"])
        signals["macro_cycle"] = macro_cycle
        component_scores = sentiment["component_scores"]
        score = sentiment["total_score"]
        risk_flags = self._risk_flags(signals)
        regime = sentiment["regime"]
        attack_level, short_position_pct, allow_trade = self._trade_policy(regime, risk_flags)
        max_position_pct = min(short_position_pct, macro_cycle["position_limit"])
        if macro_cycle["position_limit"] <= 0:
            allow_trade = False
            attack_level = "宏观空仓"
            risk_flags = [*risk_flags, "大周期系统熊市"]
        blocked_reasons = self._blocked_reasons(regime, risk_flags, allow_trade)
        if not allow_trade and macro_cycle["position_limit"] <= 0:
            blocked_reasons.append("大周期仓位上限为0")
        status = self._status(allow_trade, regime)
        summary = self._summary(
            regime,
            attack_level,
            score,
            sentiment["bull_score"],
            sentiment["bear_score"],
            sentiment["delta_score"],
            risk_flags,
        )

        next_context = {
            "trade_date": data.trade_date,
            "market_regime": regime,
            "market_score": score,
            "bull_score": sentiment["bull_score"],
            "bear_score": sentiment["bear_score"],
            "delta_score": sentiment["delta_score"],
            "ema_score": sentiment["ema_score"],
            "velocity_score": sentiment["velocity_score"],
            "acceleration_score": sentiment["acceleration_score"],
            "previous_regime": sentiment["previous_regime"],
            "static_regime": sentiment["static_regime"],
            "ice_days_count": sentiment["ice_days_count"],
            "climax_days_count": sentiment["climax_days_count"],
            "macro_regime": macro_cycle["regime"],
            "macro_score": macro_cycle["score"],
            "macro_position_limit": macro_cycle["position_limit"],
            "macro_delta_score": macro_cycle["delta_score"],
            "attack_level": attack_level,
            "allow_trade": allow_trade,
            "max_position_pct": max_position_pct,
            "risk_flags": risk_flags,
            "blocked_reasons": blocked_reasons,
            "data_quality": data.metadata.get("data_quality", {}),
            "macro_cycle": macro_cycle,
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
            bull_score=sentiment["bull_score"],
            bear_score=sentiment["bear_score"],
            delta_score=sentiment["delta_score"],
            ema_score=sentiment["ema_score"],
            velocity_score=sentiment["velocity_score"],
            acceleration_score=sentiment["acceleration_score"],
            previous_regime=sentiment["previous_regime"],
            static_regime=sentiment["static_regime"],
            ice_days_count=sentiment["ice_days_count"],
            climax_days_count=sentiment["climax_days_count"],
            macro_regime=macro_cycle["regime"],
            macro_score=macro_cycle["score"],
            macro_position_limit=macro_cycle["position_limit"],
            macro_delta_score=macro_cycle["delta_score"],
        )

    def _build_signals(self, data: MarketBreadthInput) -> dict[str, Any]:
        total_attempts = data.limit_up_count + data.failed_limit_up_count
        failed_rate_pct = (
            data.failed_limit_up_count / total_attempts * 100 if total_attempts > 0 else 0.0
        )

        return {
            "limit_up_count": data.limit_up_count,
            "limit_down_count": data.limit_down_count,
            "failed_limit_up_count": data.failed_limit_up_count,
            "failed_rate_pct": round(failed_rate_pct, 2),
            "highest_consecutive_boards": data.highest_consecutive_boards,
            "avg_next_day_premium_pct": data.avg_next_day_premium_pct,
            "promotion_rate_pct": data.promotion_rate_pct,
            "high_board_negative_count": data.high_board_negative_count,
            "metadata": data.metadata,
        }

    def _calculate_sentiment(
        self,
        data: MarketBreadthInput,
        history: list[MarketBreadthInput],
    ) -> dict[str, Any]:
        samples = self._recent_samples(history, data)
        timeline = self._sentiment_timeline(samples)
        latest = timeline[-1]
        previous = timeline[-2] if len(timeline) >= 2 else None
        normalized = latest["normalized_factors"]
        current_factors = latest["factor_values"]
        bull_score = latest["bull_score"]
        bear_score = latest["bear_score"]
        total_score = latest["total_score"]
        delta_score = latest["delta_score"]
        bear_delta = latest["bear_delta"]
        return {
            "bull_score": bull_score,
            "bear_score": bear_score,
            "total_score": total_score,
            "delta_score": delta_score,
            "bear_delta": bear_delta,
            "ema_score": latest["ema_score"],
            "velocity_score": latest["velocity_score"],
            "acceleration_score": latest["acceleration_score"],
            "static_regime": latest["static_regime"],
            "previous_regime": previous["regime"] if previous else "未知",
            "regime": latest["regime"],
            "ice_days_count": latest["ice_days_count"],
            "climax_days_count": latest["climax_days_count"],
            "high_score_days_count": latest["high_score_days_count"],
            "component_scores": {
                "bull_attack": bull_score,
                "bear_panic": bear_score,
                "sentiment_total": total_score,
                "delta_score": delta_score,
                "ema_score": latest["ema_score"],
                "velocity_score": latest["velocity_score"],
                "acceleration_score": latest["acceleration_score"],
            },
            "signals": {
                "normalization_window_days": latest["normalization_window_days"],
                "factor_values": {key: round(value, 6) for key, value in current_factors.items()},
                "normalized_factors": {key: round(value, 2) for key, value in normalized.items()},
                "bull_score": bull_score,
                "bear_score": bear_score,
                "sentiment_total": total_score,
                "delta_score": delta_score,
                "bear_delta": bear_delta,
                "ema_score": latest["ema_score"],
                "velocity_score": latest["velocity_score"],
                "acceleration_score": latest["acceleration_score"],
                "static_regime": latest["static_regime"],
                "previous_regime": previous["regime"] if previous else "未知",
                "ice_days_count": latest["ice_days_count"],
                "climax_days_count": latest["climax_days_count"],
                "high_score_days_count": latest["high_score_days_count"],
                "history_path": self._compact_history_path(timeline[-5:]),
                "total_tradable_count": self._tradable_count(data),
            },
        }

    def _calculate_macro_cycle(
        self,
        data: MarketBreadthInput,
        history: list[MarketBreadthInput],
    ) -> dict[str, Any]:
        samples = self._recent_samples(history, data)
        timeline = self._macro_timeline(samples)
        latest = timeline[-1]
        previous = timeline[-2] if len(timeline) >= 2 else None
        return {
            "regime": latest["regime"],
            "previous_regime": previous["regime"] if previous else "未知",
            "static_regime": latest["static_regime"],
            "score": latest["score"],
            "delta_score": latest["delta_score"],
            "position_limit": latest["position_limit"],
            "strategy_whitelist": latest["strategy_whitelist"],
            "factor_values": latest["factor_values"],
            "smoothed_factors": latest["smoothed_factors"],
            "factor_scores": latest["factor_scores"],
            "history_path": [
                {
                    "trade_date": row["trade_date"],
                    "regime": row["regime"],
                    "static_regime": row["static_regime"],
                    "score": row["score"],
                    "delta_score": row["delta_score"],
                    "position_limit": row["position_limit"],
                }
                for row in timeline[-5:]
            ],
            "data_quality": latest["data_quality"],
        }

    def _macro_timeline(self, samples: list[MarketBreadthInput]) -> list[dict[str, Any]]:
        raw_rows = [self._macro_factor_values(item, samples[: index + 1]) for index, item in enumerate(samples)]
        timeline = []
        previous_regime = "存量博弈市"
        for index, (sample, raw_factors) in enumerate(zip(samples, raw_rows)):
            smoothed = {
                key: self._mean_available([row[key] for row in raw_rows[max(0, index - 4) : index + 1]])
                for key in ("M1_volume_deviation", "M2_above_ma20_rate", "M3_median_return_pct", "M4_up_down_ratio", "M5_style_momentum_pct")
            }
            factor_scores = {
                "S1_volume": self._score_macro_volume(smoothed["M1_volume_deviation"]),
                "S2_ma20_breadth": self._score_macro_ma20(smoothed["M2_above_ma20_rate"]),
                "S3_median_return": self._score_macro_median_return(smoothed["M3_median_return_pct"]),
                "S4_up_down_ratio": self._score_macro_up_down(smoothed["M4_up_down_ratio"]),
                "S5_style_momentum": self._score_macro_style(smoothed["M5_style_momentum_pct"]),
            }
            score = round(
                0.25 * factor_scores["S1_volume"]
                + 0.30 * factor_scores["S2_ma20_breadth"]
                + 0.15 * factor_scores["S3_median_return"]
                + 0.15 * factor_scores["S4_up_down_ratio"]
                + 0.15 * factor_scores["S5_style_momentum"],
                2,
            )
            if index >= 5:
                delta_score = round(score - timeline[index - 5]["score"], 2)
            elif timeline:
                delta_score = round(score - timeline[0]["score"], 2)
            else:
                delta_score = 0.0
            static_regime = self._classify_static_macro_regime(score, delta_score)
            regime = self._classify_continuous_macro_regime(previous_regime, score, delta_score)
            timeline.append(
                {
                    "trade_date": sample.trade_date,
                    "factor_values": {key: self._round_optional(value) for key, value in raw_factors.items()},
                    "smoothed_factors": {key: self._round_optional(value) for key, value in smoothed.items()},
                    "factor_scores": {key: round(value, 2) for key, value in factor_scores.items()},
                    "score": score,
                    "delta_score": delta_score,
                    "static_regime": static_regime,
                    "regime": regime,
                    "position_limit": MACRO_POSITION_LIMITS[regime],
                    "strategy_whitelist": self._macro_strategy_whitelist(regime),
                    "data_quality": self._macro_data_quality(sample, raw_factors),
                }
            )
            previous_regime = regime
        return timeline

    def _macro_factor_values(
        self,
        data: MarketBreadthInput,
        samples_to_date: list[MarketBreadthInput],
    ) -> dict[str, float | None]:
        turnovers = [
            item.market_turnover_yi
            for item in samples_to_date[-20:]
            if item.market_turnover_yi is not None and item.market_turnover_yi > 0
        ]
        volume_deviation = None
        if data.market_turnover_yi is not None and data.market_turnover_yi > 0 and turnovers:
            volume_deviation = data.market_turnover_yi / (sum(turnovers) / len(turnovers))

        total_count = data.macro_total_count or self._tradable_count(data)
        above_ma20_rate = None
        if data.macro_above_ma20_count is not None and total_count:
            above_ma20_rate = data.macro_above_ma20_count / total_count

        up_count = data.macro_up_count if data.macro_up_count is not None else data.advancers
        down_count = data.macro_down_count if data.macro_down_count is not None else data.decliners
        up_down_ratio = None
        if up_count is not None and down_count is not None:
            up_down_ratio = up_count / max(down_count, 1)

        style_momentum = self._macro_style_momentum(data, samples_to_date)
        return {
            "M1_volume_deviation": volume_deviation,
            "M2_above_ma20_rate": above_ma20_rate,
            "M3_median_return_pct": data.macro_median_return_pct,
            "M4_up_down_ratio": up_down_ratio,
            "M5_style_momentum_pct": style_momentum,
        }

    @staticmethod
    def _macro_style_momentum(
        data: MarketBreadthInput,
        samples_to_date: list[MarketBreadthInput],
    ) -> float | None:
        if not data.macro_gz2000_close or not data.macro_hs300_close:
            return None
        current_relative_price = data.macro_gz2000_close / data.macro_hs300_close
        historical = [
            item
            for item in samples_to_date[:-1]
            if item.macro_gz2000_close and item.macro_hs300_close
        ]
        if len(historical) < 5:
            return None
        base = historical[-5].macro_gz2000_close / historical[-5].macro_hs300_close
        if not base:
            return None
        return (current_relative_price / base - 1) * 100

    @staticmethod
    def _mean_available(values: list[float | None]) -> float | None:
        known = [value for value in values if value is not None]
        if not known:
            return None
        return sum(known) / len(known)

    @staticmethod
    def _round_optional(value: float | None) -> float | None:
        return round(value, 6) if value is not None else None

    @staticmethod
    def _score_macro_volume(value: float | None) -> float:
        if value is None:
            return 50.0
        if value >= 1.15:
            return 100.0
        if value <= 0.85:
            return 0.0
        return max(0.0, min(100.0, 50 + ((value - 1.0) / 0.15) * 25))

    @staticmethod
    def _score_macro_ma20(value: float | None) -> float:
        if value is None:
            return 50.0
        return max(0.0, min(100.0, value * 100))

    @staticmethod
    def _score_macro_median_return(value: float | None) -> float:
        if value is None:
            return 50.0
        if value >= 1.5:
            return 100.0
        if value <= -1.5:
            return 0.0
        return max(0.0, min(100.0, ((value + 1.5) / 3.0) * 100))

    @staticmethod
    def _score_macro_up_down(value: float | None) -> float:
        if value is None:
            return 50.0
        if value >= 2.5:
            return 100.0
        if value <= 0.4:
            return 0.0
        return max(0.0, min(100.0, ((value - 0.4) / 2.1) * 100))

    @staticmethod
    def _score_macro_style(value: float | None) -> float:
        if value is None:
            return 50.0
        if value >= 2.0:
            return 100.0
        if value <= -2.0:
            return 0.0
        return max(0.0, min(100.0, ((value + 2.0) / 4.0) * 100))

    @staticmethod
    def _classify_static_macro_regime(score: float, delta_score: float) -> str:
        if score < 35:
            return "系统熊市期"
        if score <= 55:
            return "存量博弈市" if delta_score >= 0 else "震荡衰退市"
        return "增量题材牛"

    @staticmethod
    def _classify_continuous_macro_regime(previous_regime: str, score: float, delta_score: float) -> str:
        if previous_regime == "系统熊市期":
            if score > 38:
                return "存量博弈市" if delta_score >= 0 else "震荡衰退市"
            return "系统熊市期"
        if previous_regime in {"存量博弈市", "震荡衰退市"}:
            if score < 30:
                return "系统熊市期"
            if score > 58:
                return "增量题材牛"
            return "存量博弈市" if delta_score >= 0 else "震荡衰退市"
        if previous_regime == "增量题材牛":
            if score < 50:
                return "震荡衰退市" if delta_score < 0 else "存量博弈市"
            return "增量题材牛"
        return "存量博弈市"

    @staticmethod
    def _macro_strategy_whitelist(regime: str) -> list[str]:
        if regime == "增量题材牛":
            return ["首板", "连板接力", "一进二", "高标"]
        if regime == "存量博弈市":
            return ["精英抱团", "龙一", "唯一身位板"]
        if regime == "震荡衰退市":
            return ["低位首板试错", "龙头龙回头低吸"]
        return []

    @staticmethod
    def _macro_data_quality(
        data: MarketBreadthInput,
        raw_factors: dict[str, float | None],
    ) -> dict[str, Any]:
        return {
            "macro_total_count": data.macro_total_count,
            "macro_above_ma20_count": data.macro_above_ma20_count,
            "ma20_available": raw_factors["M2_above_ma20_rate"] is not None,
            "style_momentum_available": raw_factors["M5_style_momentum_pct"] is not None,
            "missing_factors": [key for key, value in raw_factors.items() if value is None],
        }

    def _sentiment_timeline(self, samples: list[MarketBreadthInput]) -> list[dict[str, Any]]:
        timeline = []
        factor_rows = [self._factor_values(item) for item in samples]
        previous_ema = None
        previous_velocity = 0.0
        previous_stage = "冰点期"
        ice_days_count = 0
        climax_days_count = 0
        high_score_days_count = 0
        alpha = 2 / (3 + 1)

        for index, (sample, current_factors) in enumerate(zip(samples, factor_rows)):
            factor_history = factor_rows[max(0, index - self.normalization_window + 1) : index + 1]
            normalized = {
                factor: self._normalize_factor(factor, current_factors[factor], factor_history)
                for factor in current_factors
            }
            bull_score = round(self._bull_score(normalized), 2)
            bear_score = round(self._bear_score(normalized), 2)
            total_score = round(bull_score - bear_score, 2)
            previous_total = timeline[-1]["total_score"] if timeline else total_score
            previous_bear = timeline[-1]["bear_score"] if timeline else bear_score
            delta_score = round(total_score - previous_total, 2)
            bear_delta = round(bear_score - previous_bear, 2)
            ema_score = (
                total_score
                if previous_ema is None
                else round(alpha * total_score + (1 - alpha) * previous_ema, 2)
            )
            velocity_score = 0.0 if previous_ema is None else round(total_score - previous_ema, 2)
            acceleration_score = round(velocity_score - previous_velocity, 2)
            static_regime = self._classify_static_regime(
                total_score,
                bull_score,
                bear_score,
                delta_score,
                bear_delta,
                sample.high_board_negative_count,
            )
            if not timeline:
                regime = static_regime
            else:
                regime = self._classify_continuous_regime(
                    previous_stage,
                    static_regime,
                    total_score,
                    bull_score,
                    bear_score,
                    delta_score,
                    bear_delta,
                    velocity_score,
                    acceleration_score,
                    sample.high_board_negative_count,
                )
            ice_days_count = ice_days_count + 1 if regime == "冰点期" else 0
            climax_days_count = climax_days_count + 1 if regime == "高潮期" else 0
            high_score_days_count = high_score_days_count + 1 if total_score > 50 else 0
            timeline.append(
                {
                    "trade_date": sample.trade_date,
                    "factor_values": current_factors,
                    "normalized_factors": normalized,
                    "normalization_window_days": len(factor_history),
                    "bull_score": bull_score,
                    "bear_score": bear_score,
                    "total_score": total_score,
                    "delta_score": delta_score,
                    "bear_delta": bear_delta,
                    "ema_score": ema_score,
                    "velocity_score": velocity_score,
                    "acceleration_score": acceleration_score,
                    "static_regime": static_regime,
                    "regime": regime,
                    "ice_days_count": ice_days_count,
                    "climax_days_count": climax_days_count,
                    "high_score_days_count": high_score_days_count,
                }
            )
            previous_stage = regime
            previous_ema = ema_score
            previous_velocity = velocity_score

        return timeline

    def _score_components(self, signals: dict[str, Any]) -> dict[str, float]:
        """Legacy component scoring retained for compatibility with older callers."""
        return {
            "limit_up_heat": self._score_limit_up_heat(signals["limit_up_count"]),
            "risk_pressure": self._score_risk_pressure(
                signals["limit_down_count"],
                signals["failed_rate_pct"],
                signals["high_board_negative_count"],
            ),
            "height": self._score_height(signals["highest_consecutive_boards"]),
            "premium": self._score_premium(signals["avg_next_day_premium_pct"]),
        }

    def _recent_samples(
        self,
        history: list[MarketBreadthInput],
        data: MarketBreadthInput,
    ) -> list[MarketBreadthInput]:
        by_date = {item.trade_date: item for item in history if item.trade_date != data.trade_date}
        ordered = [by_date[key] for key in sorted(by_date)]
        return [*ordered[-(self.normalization_window - 1) :], data]

    def _factor_values(self, data: MarketBreadthInput) -> dict[str, float]:
        total = self._tradable_count(data)
        total_attempts = data.limit_up_count + data.failed_limit_up_count
        return {
            "F1_limit_up_rate": self._safe_div(data.limit_up_count, total),
            "F2_seal_rate": self._safe_div(data.limit_up_count, total_attempts),
            "F3_next_day_premium_pct": data.avg_next_day_premium_pct or 0.0,
            "F4_promotion_rate": (data.promotion_rate_pct or 0.0) / 100,
            "F5_highest_boards": float(data.highest_consecutive_boards),
            "F6_limit_down_rate": self._safe_div(data.limit_down_count, total),
            "F7_high_board_negative_count": float(data.high_board_negative_count),
        }

    @staticmethod
    def _tradable_count(data: MarketBreadthInput) -> float:
        metadata_count = data.metadata.get("snapshot_main_board_count")
        if isinstance(metadata_count, (int, float)) and metadata_count > 0:
            return float(metadata_count)
        if data.macro_total_count is not None and data.macro_total_count > 0:
            return float(data.macro_total_count)
        advancers = data.advancers or 0
        decliners = data.decliners or 0
        total = advancers + decliners
        return float(total if total > 0 else 1)

    @staticmethod
    def _safe_div(numerator: float, denominator: float) -> float:
        return numerator / denominator if denominator else 0.0

    def _normalize_factor(
        self,
        factor: str,
        value: float,
        factor_history: list[dict[str, float]],
    ) -> float:
        values = [row[factor] for row in factor_history if row.get(factor) is not None]
        low = min(values) if values else value
        high = max(values) if values else value
        if high == low:
            low, high = NORMALIZATION_BOUNDS[factor]
        if high == low:
            return 50.0
        normalized = (value - low) / (high - low) * 100
        return max(0.0, min(100.0, normalized))

    @staticmethod
    def _bull_score(normalized: dict[str, float] | None) -> float:
        if not normalized:
            return 0.0
        return (
            0.25 * normalized["F1_limit_up_rate"]
            + 0.15 * normalized["F2_seal_rate"]
            + 0.25 * normalized["F3_next_day_premium_pct"]
            + 0.20 * normalized["F4_promotion_rate"]
            + 0.15 * normalized["F5_highest_boards"]
        )

    @staticmethod
    def _bear_score(normalized: dict[str, float] | None) -> float:
        if not normalized:
            return 0.0
        return (
            0.56 * normalized["F6_limit_down_rate"]
            + 0.44 * normalized["F7_high_board_negative_count"]
        )

    @staticmethod
    def _compact_history_path(timeline: list[dict[str, Any]]) -> list[dict[str, Any]]:
        return [
            {
                "trade_date": row["trade_date"],
                "regime": row["regime"],
                "static_regime": row["static_regime"],
                "sentiment_total": row["total_score"],
                "delta_score": row["delta_score"],
                "velocity_score": row["velocity_score"],
                "acceleration_score": row["acceleration_score"],
            }
            for row in timeline
        ]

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
        if signals["high_board_negative_count"] >= 3:
            flags.append("高位股负反馈")
        if signals.get("bear_score", 0) >= 70:
            flags.append("空头恐慌偏高")
        if signals.get("delta_score", 0) <= -20:
            flags.append("情绪快速转弱")
        if signals.get("climax_days_count", 0) >= 2:
            flags.append("高潮钝化风险")
        if signals.get("ice_days_count", 0) >= 3:
            flags.append("连续冰点蓄能")
        return flags

    @staticmethod
    def _classify_static_regime(
        score: float,
        bull_score: float,
        bear_score: float,
        delta_score: float,
        bear_delta: float,
        high_board_negative_count: int,
    ) -> str:
        if delta_score < -20 or bear_delta > 30 or high_board_negative_count >= 3:
            return "退潮期"
        if score > 50 and bull_score > 80:
            return "高潮期"
        if score < -40 and abs(delta_score) < 10:
            return "冰点期"
        if score < -20 and delta_score > 15:
            return "酝酿期"
        if -20 <= score <= 40 and delta_score > 0:
            return "发酵期"
        if score < -40:
            return "冰点期"
        if score < -20:
            return "退潮期" if bear_score >= 50 or delta_score < 0 else "酝酿期"
        if score <= 50:
            return "发酵期" if delta_score >= 0 else "退潮期"
        return "发酵期"

    @staticmethod
    def _classify_continuous_regime(
        previous_stage: str,
        static_stage: str,
        score: float,
        bull_score: float,
        bear_score: float,
        delta_score: float,
        bear_delta: float,
        velocity_score: float,
        acceleration_score: float,
        high_board_negative_count: int,
    ) -> str:
        if high_board_negative_count >= 5 or bear_delta > 35:
            return "退潮期"

        if previous_stage == "冰点期":
            if delta_score > 20 or velocity_score > 18 or score > -20:
                return "酝酿期"
            return "冰点期"

        if previous_stage == "酝酿期":
            if score > 10 and (delta_score > 0 or velocity_score > 8):
                return "发酵期"
            if high_board_negative_count > 3 or delta_score < -15 or (
                acceleration_score < -20 and score <= 10
            ):
                return "冰点期"
            return "酝酿期"

        if previous_stage == "发酵期":
            if static_stage == "高潮期" and delta_score >= -5:
                return "高潮期"
            if delta_score < -25 or high_board_negative_count > 5 or bear_delta > 30:
                return "退潮期"
            if score < -35 and velocity_score < -15:
                return "退潮期"
            return "发酵期"

        if previous_stage == "高潮期":
            if delta_score < -10 or high_board_negative_count > 3 or bear_score >= 55:
                return "退潮期"
            return "高潮期"

        if previous_stage == "退潮期":
            if score < -40 and abs(delta_score) < 10:
                return "冰点期"
            if delta_score > 25 and velocity_score > 15 and high_board_negative_count <= 1:
                return "酝酿期"
            return "退潮期"

        return static_stage

    @staticmethod
    def _trade_policy(regime: str, risk_flags: list[str]) -> tuple[str, float, bool]:
        severe_flags = {"昨日涨停负溢价", "高位股负反馈", "情绪快速转弱"}
        severe_count = len(severe_flags.intersection(risk_flags))
        if regime == "高潮期":
            return "只卖不买", 0.0, False
        if regime == "发酵期":
            if severe_count >= 2 or len(risk_flags) >= 4:
                return "防守", 0.0, False
            return "标准出手", 0.15, True
        if regime == "酝酿期":
            if severe_count >= 2:
                return "防守", 0.0, False
            return "轻仓试错", 0.08, True
        if regime == "退潮期":
            return "防守", 0.0, False
        return "空仓", 0.0, False

    @staticmethod
    def _blocked_reasons(regime: str, risk_flags: list[str], allow_trade: bool) -> list[str]:
        if allow_trade:
            return []
        reasons = []
        if regime in {"冰点期", "退潮期", "高潮期"}:
            reasons.append(f"市场处于{regime}")
        reasons.extend(risk_flags)
        return reasons

    @staticmethod
    def _status(allow_trade: bool, regime: str) -> str:
        if allow_trade and regime == "发酵期":
            return "pass"
        if allow_trade:
            return "watch"
        return "block"

    @staticmethod
    def _summary(
        regime: str,
        attack_level: str,
        score: float,
        bull_score: float,
        bear_score: float,
        delta_score: float,
        risk_flags: list[str],
    ) -> str:
        risk_text = "，风险：" + "、".join(risk_flags) if risk_flags else "，风险可控"
        return (
            f"市场周期为{regime}，情绪分{score:.1f}，"
            f"多头{bull_score:.1f}/空头{bear_score:.1f}/变化{delta_score:.1f}，"
            f"建议{attack_level}{risk_text}。"
        )
