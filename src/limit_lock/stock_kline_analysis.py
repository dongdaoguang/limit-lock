"""Stock K-line cycle scoring for the limit-up trading workflow."""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any

from .contracts import ModuleResult


@dataclass(frozen=True)
class StockKlineAnalysisInput:
    """Historical K-line data and optional limit-up context for one stock."""

    trade_date: str
    code: str
    name: str
    kline_rows: list[dict[str, Any]]
    current_limit_row: dict[str, Any] = field(default_factory=dict)
    historical_limit_rows: list[dict[str, Any]] = field(default_factory=list)
    previous_feedback_rows: list[dict[str, Any]] = field(default_factory=list)
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class StockKlineAnalysisResult:
    """Reusable K-line analysis result for one stock."""

    trade_date: str
    code: str
    name: str
    kline_score: float
    cycle_phase: str
    trend_structure: str
    volume_price_state: str
    price_position_state: str
    limit_memory_state: str
    kline_model_version: str
    factor_states: dict[str, str]
    component_scores: dict[str, float]
    metrics: dict[str, Any]
    probability_caps: dict[str, Any] = field(default_factory=dict)
    probability_estimates: dict[str, float] = field(default_factory=dict)
    risk_flags: list[str] = field(default_factory=list)
    score_reasons: dict[str, str] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "trade_date": self.trade_date,
            "code": self.code,
            "name": self.name,
            "kline_score": self.kline_score,
            "cycle_phase": self.cycle_phase,
            "trend_structure": self.trend_structure,
            "volume_price_state": self.volume_price_state,
            "price_position_state": self.price_position_state,
            "limit_memory_state": self.limit_memory_state,
            "kline_model_version": self.kline_model_version,
            "factor_states": self.factor_states,
            "component_scores": self.component_scores,
            "metrics": self.metrics,
            "probability_caps": self.probability_caps,
            "probability_estimates": self.probability_estimates,
            "risk_flags": self.risk_flags,
            "score_reasons": self.score_reasons,
        }


@dataclass(frozen=True)
class StockKlineAnalysisBatchResult(ModuleResult):
    """Batch K-line analysis result for downstream candidate selection."""

    analyses: list[dict[str, Any]] = field(default_factory=list)
    analysis_by_code: dict[str, dict[str, Any]] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        data = super().to_dict()
        data.update(
            {
                "analyses": self.analyses,
                "analysis_by_code": self.analysis_by_code,
            }
        )
        return data


class StockKlineAnalysisAnalyzer:
    """Score a stock's own K-line cycle, trend, volume, memory, and risk."""

    module_name = "stock_kline_analysis"

    def analyze(self, inputs: list[StockKlineAnalysisInput], trade_date: str | None = None) -> StockKlineAnalysisBatchResult:
        results = [self.analyze_one(item) for item in inputs]
        analyses = [result.to_dict() for result in results]
        analyses.sort(key=lambda item: (-to_float(item.get("kline_score")) or 0, item.get("code", "")))
        analysis_by_code = {item["code"]: item for item in analyses}
        top = analyses[0] if analyses else {}
        status = "pass" if any(item["kline_score"] >= 70 for item in analyses) else ("watch" if analyses else "block")
        score = float(top.get("kline_score") or 0.0)
        run_date = trade_date or (inputs[0].trade_date if inputs else "")

        return StockKlineAnalysisBatchResult(
            module=self.module_name,
            trade_date=run_date,
            status=status,
            score=score,
            summary=self._summary(analyses),
            signals={
                "analysis_count": len(analyses),
                "top_analysis": top,
                "phase_counts": count_by_key(analyses, "cycle_phase"),
            },
            risk_flags=merge_risk_flags(*(item.get("risk_flags", []) for item in analyses[:5])),
            next_context={
                "trade_date": run_date,
                "analysis_count": len(analyses),
                "analysis_by_code": analysis_by_code,
                "preferred_next_modules": ["intraday_candidates"] if analyses else [],
            },
            analyses=analyses,
            analysis_by_code=analysis_by_code,
        )

    def analyze_one(self, data: StockKlineAnalysisInput) -> StockKlineAnalysisResult:
        rows = normalize_kline_rows(data.kline_rows, data.trade_date)
        metrics = build_kline_metrics(rows, data)
        cycle_phase = classify_cycle_phase(metrics)
        trend_structure = classify_trend_structure(metrics)
        volume_price_state = classify_volume_price_state(metrics)
        price_position_state = classify_price_position_state(metrics)
        limit_memory_state = classify_limit_memory_state(metrics)
        factor_states = {
            "cycle_phase": cycle_phase,
            "trend_structure": trend_structure,
            "volume_price": volume_price_state,
            "price_position": price_position_state,
            "limit_memory": limit_memory_state,
            "volatility_compression": classify_volatility_compression_state(metrics),
            "chip_pressure": classify_chip_pressure_state(metrics),
            "gap_structure": classify_gap_structure_state(metrics),
            "trend_efficiency": classify_trend_efficiency_state(metrics),
            "candle_context": classify_candle_context_state(metrics),
        }
        component_scores, score_reasons = score_components(
            cycle_phase,
            trend_structure,
            volume_price_state,
            price_position_state,
            limit_memory_state,
            factor_states,
            metrics,
        )
        risk_flags, risk_penalty, risk_reason = score_kline_risk(metrics, cycle_phase, factor_states)
        component_scores["risk_penalty"] = risk_penalty
        score_reasons["risk_penalty"] = risk_reason
        kline_score = round(max(0.0, min(100.0, sum(component_scores.values()))), 2)
        probability_caps = build_probability_caps(metrics, cycle_phase, factor_states, risk_flags)
        probability_estimates = estimate_limit_probabilities(kline_score, cycle_phase, factor_states, probability_caps)

        return StockKlineAnalysisResult(
            trade_date=data.trade_date,
            code=normalize_code(data.code),
            name=data.name,
            kline_score=kline_score,
            cycle_phase=cycle_phase,
            trend_structure=trend_structure,
            volume_price_state=volume_price_state,
            price_position_state=price_position_state,
            limit_memory_state=limit_memory_state,
            kline_model_version="v2",
            factor_states=factor_states,
            component_scores=component_scores,
            metrics=metrics,
            probability_caps=probability_caps,
            probability_estimates=probability_estimates,
            risk_flags=risk_flags,
            score_reasons=score_reasons,
        )

    @staticmethod
    def _summary(analyses: list[dict[str, Any]]) -> str:
        if not analyses:
            return "没有可分析的个股K线样本。"
        top = analyses[0]
        strong_count = sum(1 for item in analyses if item.get("kline_score", 0) >= 70)
        return (
            f"完成{len(analyses)}只股票K线周期分析，"
            f"{strong_count}只评分>=70，最高为{top.get('name')}({top.get('code')}) {top.get('kline_score')}分。"
        )


def build_kline_metrics(rows: list[dict[str, Any]], data: StockKlineAnalysisInput) -> dict[str, Any]:
    if not rows:
        return {"row_count": 0, "data_quality": "empty"}

    closes = [row["close"] for row in rows]
    highs = [row["high"] for row in rows]
    lows = [row["low"] for row in rows]
    amounts = [row.get("amount") or 0.0 for row in rows]
    volumes = [row.get("volume") or 0.0 for row in rows]
    turnovers = [row.get("turnover_pct") for row in rows if row.get("turnover_pct") is not None]
    current = rows[-1]
    previous = rows[-2] if len(rows) >= 2 else None
    close = current["close"]
    high = current["high"]
    low = current["low"]
    open_price = current["open"]
    previous_close = previous["close"] if previous else None

    ma5 = moving_average(closes, 5)
    ma10 = moving_average(closes, 10)
    ma20 = moving_average(closes, 20)
    ma60 = moving_average(closes, 60)
    previous_ma20 = moving_average(closes[:-5], 20) if len(closes) >= 25 else None
    ma20_slope_pct = pct_change(ma20, previous_ma20)

    high60_previous = max(highs[-61:-1]) if len(highs) >= 61 else (max(highs[:-1]) if len(highs) > 1 else None)
    low120 = min(lows[-120:])
    high120 = max(highs[-120:])
    high60 = max(highs[-60:])
    amount_avg5 = average(amounts[-6:-1]) if len(amounts) >= 6 else average(amounts[:-1])
    amount_avg20 = average(amounts[-21:-1]) if len(amounts) >= 21 else average(amounts[:-1])
    volume_avg20 = average(volumes[-21:-1]) if len(volumes) >= 21 else average(volumes[:-1])
    turnover_avg20 = average(turnovers[-20:])

    limit_flags = build_limit_flags(rows)
    failed_open_count = to_float(data.current_limit_row.get("failed_open_count")) or 0.0
    first_limit_time = format_hhmmss(data.current_limit_row.get("first_limit_time"))
    limit_up_count_20d = sum(limit_flags[-20:])
    limit_up_count_60d = sum(limit_flags[-60:])
    days_since_last_limit_up = days_since_previous_true(limit_flags)
    failed_limit_count_20d = count_failed_limit_rows(data.historical_limit_rows, 20)
    historical_premium = average(
        [
            value
            for value in (to_float(row.get("current_change_pct")) for row in data.previous_feedback_rows)
            if value is not None
        ]
    )
    historical_promotion_rate = promotion_rate(data.previous_feedback_rows)

    amplitude_pct = pct_ratio(high - low, previous_close)
    upper_shadow_pct = pct_ratio(high - max(open_price, close), previous_close)
    lower_shadow_pct = pct_ratio(min(open_price, close) - low, previous_close)
    body_pct = pct_ratio(close - open_price, previous_close)
    close_position = (close - low) / (high - low) if high > low else 1.0
    daily_change_pcts = build_daily_change_pcts(closes)
    close_positions = build_close_positions(rows)
    upper_shadows = build_upper_shadow_pcts(rows)
    true_range_pcts = build_true_range_pcts(rows)
    previous_rows = rows[:-1]
    previous_true_range_pcts = true_range_pcts[:-1]
    atr5_pct = average(true_range_pcts[-5:])
    atr20_pct = average(true_range_pcts[-20:])
    pre_atr5_pct = average(previous_true_range_pcts[-5:])
    pre_atr20_pct = average(previous_true_range_pcts[-20:])
    range_width_20d_pct = range_width_pct(rows[-20:])
    range_width_60d_pct = range_width_pct(rows[-60:])
    pre_range_width_20d_pct = range_width_pct(previous_rows[-20:])
    volatility_ratio_5_20 = ratio(pre_atr5_pct, pre_atr20_pct)
    compression_days_20d = count_compression_days(previous_rows[-20:])
    breakout_after_compression = bool(
        high60_previous
        and close >= high60_previous * 0.995
        and (
            (volatility_ratio_5_20 is not None and volatility_ratio_5_20 <= 0.9)
            or (compression_days_20d >= 8 and (pre_range_width_20d_pct or 0.0) <= 18)
        )
    )
    overhead60 = overhead_pressure_ratio(rows[-60:-1], close)
    overhead120 = overhead_pressure_ratio(rows[-120:-1], close)
    nearby_pressure = nearby_pressure_ratio(rows[-120:-1], close, 5.0)
    pressure_above = nearest_pressure_distance_pct(rows[-120:-1], close)
    gap_open_pct = pct_change(open_price, previous_close)
    gap_low_pct = pct_change(low, previous_close)
    gap_filled = bool(previous_close and low <= previous_close * 1.002)
    gap_count_5d = count_gap_opens(rows[-5:])
    trend_efficiency_10d = trend_efficiency(closes[-11:], daily_change_pcts[-10:])
    trend_efficiency_20d = trend_efficiency(closes[-21:], daily_change_pcts[-20:])
    higher_low_count_10d = count_higher_values(lows[-10:])
    higher_high_count_10d = count_higher_values(highs[-10:])
    close_above_ma5_days = count_close_above_ma(closes, 5)
    three_day_close_position_avg = average(close_positions[-3:])
    three_day_upper_shadow_avg = average(upper_shadows[-3:])
    pre_breakout_pullback_pct = max_drawdown_pct(closes[-6:-1])
    pre_breakout_volume_shrink = volume_shrank_before_current(volumes)
    last_negative_candle_absorbed = bool(
        previous
        and previous.get("close", 0) < previous.get("open", 0)
        and close > previous.get("open", 0)
    )

    metrics = {
        "row_count": len(rows),
        "data_quality": "ok" if len(rows) >= 60 else "insufficient",
        "trade_date": current.get("trade_date"),
        "close": round(close, 4),
        "previous_close": previous_close,
        "return_3d_pct": round(return_over_period(closes, 3), 2),
        "return_5d_pct": round(return_over_period(closes, 5), 2),
        "return_10d_pct": round(return_over_period(closes, 10), 2),
        "return_20d_pct": round(return_over_period(closes, 20), 2),
        "return_60d_pct": round(return_over_period(closes, 60), 2),
        "ma5": round_or_none(ma5),
        "ma10": round_or_none(ma10),
        "ma20": round_or_none(ma20),
        "ma60": round_or_none(ma60),
        "ma20_slope_pct": round_or_none(ma20_slope_pct),
        "ma_alignment": classify_ma_alignment(ma5, ma10, ma20),
        "distance_to_ma5_pct": round_or_none(pct_change(close, ma5)),
        "distance_to_ma10_pct": round_or_none(pct_change(close, ma10)),
        "distance_to_ma20_pct": round_or_none(pct_change(close, ma20)),
        "breakout_60d_high": bool(high60_previous and close >= high60_previous * 0.995),
        "price_position_120d_pct": round(price_position(close, low120, high120), 2),
        "drawdown_from_60d_high_pct": round(pct_change(close, high60), 2) if high60 else None,
        "amount_ratio_5d": round_or_none(ratio(current.get("amount"), amount_avg5)),
        "amount_ratio_20d": round_or_none(ratio(current.get("amount"), amount_avg20)),
        "volume_ratio_20d": round_or_none(ratio(current.get("volume"), volume_avg20)),
        "turnover_ratio_20d": round_or_none(ratio(current.get("turnover_pct"), turnover_avg20)),
        "turnover_pct": current.get("turnover_pct"),
        "limit_up_count_20d": limit_up_count_20d,
        "limit_up_count_60d": limit_up_count_60d,
        "days_since_last_limit_up": days_since_last_limit_up,
        "failed_limit_count_20d": failed_limit_count_20d,
        "historical_next_day_premium_pct": round_or_none(historical_premium),
        "historical_promotion_rate_pct": round_or_none(historical_promotion_rate),
        "failed_open_count": failed_open_count,
        "first_limit_time": first_limit_time,
        "amplitude_pct": round_or_none(amplitude_pct),
        "upper_shadow_pct": round_or_none(upper_shadow_pct),
        "lower_shadow_pct": round_or_none(lower_shadow_pct),
        "body_pct": round_or_none(body_pct),
        "close_position_in_range": round(close_position, 4),
        "atr5_pct": round_or_none(atr5_pct),
        "atr20_pct": round_or_none(atr20_pct),
        "pre_atr5_pct": round_or_none(pre_atr5_pct),
        "pre_atr20_pct": round_or_none(pre_atr20_pct),
        "volatility_ratio_5_20": round_or_none(volatility_ratio_5_20),
        "range_width_20d_pct": round_or_none(range_width_20d_pct),
        "range_width_60d_pct": round_or_none(range_width_60d_pct),
        "pre_range_width_20d_pct": round_or_none(pre_range_width_20d_pct),
        "compression_days_20d": compression_days_20d,
        "breakout_after_compression": breakout_after_compression,
        "overhead_pressure_ratio_60d": round_or_none(overhead60),
        "overhead_pressure_ratio_120d": round_or_none(overhead120),
        "nearby_pressure_ratio_5pct": round_or_none(nearby_pressure),
        "volume_price_pressure_above_pct": round_or_none(pressure_above),
        "gap_open_pct": round_or_none(gap_open_pct),
        "gap_low_pct": round_or_none(gap_low_pct),
        "gap_filled": gap_filled,
        "gap_count_5d": gap_count_5d,
        "trend_efficiency_10d": round_or_none(trend_efficiency_10d),
        "trend_efficiency_20d": round_or_none(trend_efficiency_20d),
        "higher_low_count_10d": higher_low_count_10d,
        "higher_high_count_10d": higher_high_count_10d,
        "close_above_ma5_days": close_above_ma5_days,
        "three_day_close_position_avg": round_or_none(three_day_close_position_avg),
        "three_day_upper_shadow_avg": round_or_none(three_day_upper_shadow_avg),
        "pre_breakout_pullback_pct": round_or_none(pre_breakout_pullback_pct),
        "pre_breakout_volume_shrink": pre_breakout_volume_shrink,
        "last_negative_candle_absorbed": last_negative_candle_absorbed,
    }
    return metrics


def classify_cycle_phase(metrics: dict[str, Any]) -> str:
    if metrics.get("row_count", 0) < 40:
        return "unknown"

    ret5 = metrics.get("return_5d_pct") or 0.0
    ret10 = metrics.get("return_10d_pct") or 0.0
    ret20 = metrics.get("return_20d_pct") or 0.0
    ret60 = metrics.get("return_60d_pct") or 0.0
    amount_ratio = metrics.get("amount_ratio_20d") or 0.0
    distance_ma5 = metrics.get("distance_to_ma5_pct") or 0.0
    distance_ma20 = metrics.get("distance_to_ma20_pct") or 0.0
    upper_shadow = metrics.get("upper_shadow_pct") or 0.0
    price_pos = metrics.get("price_position_120d_pct") or 0.0
    failed_open = metrics.get("failed_open_count") or 0.0
    ma_alignment = metrics.get("ma_alignment")
    ma20_slope = metrics.get("ma20_slope_pct") or 0.0
    limit20 = metrics.get("limit_up_count_20d") or 0
    breakout = bool(metrics.get("breakout_60d_high"))
    first_time = time_as_int(metrics.get("first_limit_time"))

    if (ret20 >= 45 or ret10 >= 30) and (
        amount_ratio >= 4.5 or upper_shadow >= 3.0 or distance_ma5 >= 12 or failed_open >= 3
    ):
        return "exhaustion"
    if ma_alignment == "bearish" and ma20_slope < 0 and not breakout:
        return "downtrend_noise"
    if price_pos >= 88 and (ret20 >= 30 or distance_ma20 >= 25):
        return "high_extension"
    if limit20 >= 2 and ret5 >= 18 and (amount_ratio <= 1.5 or first_time <= 93500):
        return "acceleration"
    if breakout and ret20 <= 35 and 35 <= price_pos <= 88 and 1.2 <= amount_ratio <= 4.0:
        return "base_breakout"
    if limit20 <= 2 and ret10 <= 28 and ma_alignment in {"bullish", "mixed"} and 1.1 <= amount_ratio <= 4.0:
        return "launch_confirm"
    if ma_alignment == "bullish" and 8 <= ret20 <= 45 and distance_ma5 <= 12:
        if failed_open >= 1 or amount_ratio >= 1.8:
            return "healthy_divergence"
        return "main_rising"
    if ret60 < 0 or price_pos <= 35:
        return "rebound_only"
    return "unknown"


def classify_trend_structure(metrics: dict[str, Any]) -> str:
    ma_alignment = metrics.get("ma_alignment")
    ma20_slope = metrics.get("ma20_slope_pct") or 0.0
    breakout = bool(metrics.get("breakout_60d_high"))
    distance_ma20 = metrics.get("distance_to_ma20_pct")

    if ma_alignment == "bullish" and ma20_slope >= 0:
        return "ma_bullish"
    if breakout and (distance_ma20 is None or distance_ma20 >= 0):
        return "breakout_above_ma"
    if ma_alignment == "mixed" and (distance_ma20 is None or distance_ma20 >= 0):
        return "ma_mixed_breakout"
    if ma_alignment == "bearish":
        return "ma_bearish"
    if distance_ma20 is not None and distance_ma20 < 0:
        return "below_ma20"
    return "neutral_trend"


def classify_volume_price_state(metrics: dict[str, Any]) -> str:
    amount_ratio = metrics.get("amount_ratio_20d") or 0.0
    failed_open = metrics.get("failed_open_count") or 0.0
    first_time = time_as_int(metrics.get("first_limit_time"))

    if 1.5 <= amount_ratio <= 3.0 and failed_open <= 1:
        return "healthy_volume_breakout"
    if amount_ratio <= 1.5 and first_time <= 93500 and failed_open == 0:
        return "consistent_shrink_board"
    if 1.2 <= amount_ratio <= 4.0 and failed_open <= 2:
        return "healthy_turnover"
    if amount_ratio >= 5.0 and failed_open >= 2:
        return "volume_blowoff"
    if amount_ratio < 1.0:
        return "insufficient_volume"
    return "neutral_volume"


def classify_price_position_state(metrics: dict[str, Any]) -> str:
    price_pos = metrics.get("price_position_120d_pct") or 0.0
    breakout = bool(metrics.get("breakout_60d_high"))
    distance_ma20 = metrics.get("distance_to_ma20_pct") or 0.0
    ret20 = metrics.get("return_20d_pct") or 0.0

    if breakout and 40 <= price_pos <= 85 and ret20 <= 35:
        return "platform_breakout"
    if 55 <= price_pos <= 85 and distance_ma20 <= 20:
        return "mid_rising_position"
    if price_pos >= 88 and (ret20 >= 30 or distance_ma20 >= 25):
        return "high_extension"
    if price_pos <= 35:
        return "low_rebound_position"
    return "neutral_position"


def classify_limit_memory_state(metrics: dict[str, Any]) -> str:
    limit60 = metrics.get("limit_up_count_60d") or 0
    failed20 = metrics.get("failed_limit_count_20d") or 0
    premium = metrics.get("historical_next_day_premium_pct")

    if limit60 >= 3 and failed20 <= 1 and (premium is None or premium >= 0):
        return "active_good_memory"
    if limit60 <= 1 and failed20 == 0:
        return "fresh_start"
    if failed20 >= 3 or (premium is not None and premium < -2):
        return "poor_limit_memory"
    if limit60 >= 2:
        return "active_mixed_memory"
    return "neutral_memory"


def classify_volatility_compression_state(metrics: dict[str, Any]) -> str:
    ratio_5_20 = metrics.get("volatility_ratio_5_20")
    compression_days = metrics.get("compression_days_20d") or 0
    breakout_after_compression = bool(metrics.get("breakout_after_compression"))
    range20 = metrics.get("pre_range_width_20d_pct") or metrics.get("range_width_20d_pct") or 0.0
    price_pos = metrics.get("price_position_120d_pct") or 0.0
    ret20 = metrics.get("return_20d_pct") or 0.0

    if breakout_after_compression and compression_days >= 8 and range20 <= 25:
        return "compression_breakout"
    if breakout_after_compression:
        return "normal_breakout"
    if ratio_5_20 is not None and ratio_5_20 <= 0.75 and compression_days >= 8:
        return "compressed_not_breakout"
    if price_pos >= 88 and ret20 >= 30 and (ratio_5_20 is None or ratio_5_20 >= 1.2):
        return "volatility_expansion_high"
    if range20 >= 35:
        return "wide_range_breakout"
    return "neutral_volatility"


def classify_chip_pressure_state(metrics: dict[str, Any]) -> str:
    overhead60 = metrics.get("overhead_pressure_ratio_60d")
    overhead120 = metrics.get("overhead_pressure_ratio_120d")
    nearby = metrics.get("nearby_pressure_ratio_5pct")
    breakout = bool(metrics.get("breakout_60d_high"))
    upper_shadow = metrics.get("upper_shadow_pct") or 0.0

    overhead = overhead120 if overhead120 is not None else overhead60
    if nearby is not None and nearby >= 0.35 and upper_shadow >= 3:
        return "failed_at_pressure"
    if breakout and overhead is not None and overhead <= 0.18:
        return "pressure_cleared"
    if overhead is not None and overhead <= 0.15:
        return "low_overhead_pressure"
    if nearby is not None and nearby >= 0.30:
        return "near_pressure_zone"
    if overhead is not None and overhead >= 0.45:
        return "heavy_overhead_pressure"
    return "neutral_pressure"


def classify_gap_structure_state(metrics: dict[str, Any]) -> str:
    gap_open = metrics.get("gap_open_pct") or 0.0
    gap_filled = bool(metrics.get("gap_filled"))
    gap_count = metrics.get("gap_count_5d") or 0
    close_position = metrics.get("close_position_in_range") or 0.0
    upper_shadow = metrics.get("upper_shadow_pct") or 0.0
    amount_ratio = metrics.get("amount_ratio_20d") or 0.0
    price_pos = metrics.get("price_position_120d_pct") or 0.0
    breakout = bool(metrics.get("breakout_60d_high"))

    if gap_open >= 3 and breakout and not gap_filled and close_position >= 0.9:
        return "gap_and_breakout"
    if gap_open >= 3 and not gap_filled and close_position >= 0.85:
        return "strong_gap_hold"
    if gap_open >= 2 and gap_filled and close_position >= 0.85:
        return "gap_filled_then_limit"
    if price_pos >= 88 and gap_count >= 2 and amount_ratio >= 3 and upper_shadow >= 2:
        return "high_gap_exhaustion"
    return "neutral_gap"


def classify_trend_efficiency_state(metrics: dict[str, Any]) -> str:
    eff10 = metrics.get("trend_efficiency_10d") or 0.0
    eff20 = metrics.get("trend_efficiency_20d") or 0.0
    higher_lows = metrics.get("higher_low_count_10d") or 0
    higher_highs = metrics.get("higher_high_count_10d") or 0
    close_above_ma5 = metrics.get("close_above_ma5_days") or 0
    ret20 = metrics.get("return_20d_pct") or 0.0
    amplitude = metrics.get("amplitude_pct") or 0.0

    if eff20 >= 55 and higher_lows >= 6 and higher_highs >= 5:
        return "efficient_rising"
    if 35 <= eff20 < 55 and close_above_ma5 >= 3 and ret20 <= 35:
        return "grinding_breakout"
    if ret20 >= 30 and amplitude >= 10 and eff10 < 30:
        return "unstable_extension"
    if eff20 < 25 and ret20 > 10:
        return "choppy_rising"
    return "neutral_efficiency"


def classify_candle_context_state(metrics: dict[str, Any]) -> str:
    close_pos_avg = metrics.get("three_day_close_position_avg") or 0.0
    upper_shadow_avg = metrics.get("three_day_upper_shadow_avg") or 0.0
    volume_shrink = bool(metrics.get("pre_breakout_volume_shrink"))
    pullback = metrics.get("pre_breakout_pullback_pct") or 0.0
    absorbed = bool(metrics.get("last_negative_candle_absorbed"))
    upper_shadow = metrics.get("upper_shadow_pct") or 0.0
    amount_ratio = metrics.get("amount_ratio_20d") or 0.0

    if volume_shrink and 2 <= pullback <= 10 and close_pos_avg >= 0.75:
        return "shrink_pullback_breakout"
    if absorbed and close_pos_avg >= 0.75:
        return "bullish_engulf_context"
    if close_pos_avg >= 0.85 and upper_shadow_avg <= 2:
        return "strong_multi_day_close"
    if upper_shadow_avg >= 3 or (upper_shadow >= 4 and amount_ratio >= 3):
        return "multi_day_pressure"
    return "neutral_candle_context"


def score_components(
    cycle_phase: str,
    trend_structure: str,
    volume_price_state: str,
    price_position_state: str,
    limit_memory_state: str,
    factor_states: dict[str, str],
    metrics: dict[str, Any],
) -> tuple[dict[str, float], dict[str, str]]:
    cycle_score, cycle_reason = score_cycle_phase(cycle_phase)
    trend_score, trend_reason = score_trend_structure(trend_structure)
    volume_score, volume_reason = score_volume_price(volume_price_state)
    price_score, price_reason = score_price_position(price_position_state)
    memory_score, memory_reason = score_limit_memory(limit_memory_state)
    volatility_score, volatility_reason = score_volatility_compression(factor_states["volatility_compression"])
    pressure_score, pressure_reason = score_chip_pressure(factor_states["chip_pressure"])
    gap_score, gap_reason = score_gap_structure(factor_states["gap_structure"])
    efficiency_score, efficiency_reason = score_trend_efficiency(factor_states["trend_efficiency"])
    candle_score, candle_reason = score_candle_context(factor_states["candle_context"])
    return (
        {
            "cycle_phase": cycle_score,
            "trend_structure": trend_score,
            "price_position": price_score,
            "volume_price": volume_score,
            "limit_memory": memory_score,
            "volatility_compression": volatility_score,
            "chip_pressure": pressure_score,
            "gap_structure": gap_score,
            "trend_efficiency": efficiency_score,
            "candle_context": candle_score,
        },
        {
            "cycle_phase": cycle_reason,
            "trend_structure": trend_reason,
            "price_position": price_reason,
            "volume_price": volume_reason,
            "limit_memory": memory_reason,
            "volatility_compression": volatility_reason,
            "chip_pressure": pressure_reason,
            "gap_structure": gap_reason,
            "trend_efficiency": efficiency_reason,
            "candle_context": candle_reason,
        },
    )


def score_cycle_phase(phase: str) -> tuple[float, str]:
    scores = {
        "base_breakout": (20, "平台突破，处于短线启动的高价值阶段"),
        "launch_confirm": (19, "启动确认，适合进入次日晋级观察"),
        "main_rising": (18, "主升阶段，趋势和资金合力仍较好"),
        "healthy_divergence": (16, "主升中的健康分歧，次日需竞价确认弱转强"),
        "acceleration": (13, "加速一致，强度高但买入可达性和分歧风险需要折价"),
        "high_extension": (8, "高位延伸，继续封板难度上升"),
        "rebound_only": (6, "超跌反抽，趋势持续性不足"),
        "downtrend_noise": (3, "下跌趋势中的单日涨停，持续性存疑"),
        "exhaustion": (1, "高位衰竭，封板概率需要硬降"),
        "unknown": (8, "K线数据不足或阶段不清，按保守中性处理"),
    }
    return scores.get(phase, scores["unknown"])


def score_trend_structure(state: str) -> tuple[float, str]:
    scores = {
        "ma_bullish": (12, "均线多头且中期趋势向上"),
        "breakout_above_ma": (11, "突破重要区间并站上主要均线"),
        "ma_mixed_breakout": (9, "均线缠绕后转强，趋势正在改善"),
        "neutral_trend": (6, "趋势结构中性"),
        "below_ma20": (3, "仍受MA20压制"),
        "ma_bearish": (1, "均线空头，趋势尚未扭转"),
    }
    return scores.get(state, scores["neutral_trend"])


def score_volume_price(state: str) -> tuple[float, str]:
    scores = {
        "healthy_volume_breakout": (15, "成交额温和放大，突破确认较健康"),
        "healthy_turnover": (12, "量价配合尚可，存在正常换手"),
        "consistent_shrink_board": (9, "缩量一致强，但买入可达性不足"),
        "neutral_volume": (7, "量价结构中性"),
        "insufficient_volume": (3, "量能不足，封板确认度有限"),
        "volume_blowoff": (1, "爆量分歧，存在衰竭或兑现风险"),
    }
    return scores.get(state, scores["neutral_volume"])


def score_price_position(state: str) -> tuple[float, str]:
    scores = {
        "platform_breakout": (10, "刚突破平台且位置未过热"),
        "mid_rising_position": (8, "主升中段，价格位置可接受"),
        "neutral_position": (5, "价格位置中性"),
        "low_rebound_position": (4, "低位反抽，仍需趋势确认"),
        "high_extension": (1, "价格处于高位延伸区，风险明显上升"),
    }
    return scores.get(state, scores["neutral_position"])


def score_limit_memory(state: str) -> tuple[float, str]:
    scores = {
        "active_good_memory": (7, "历史涨停活跃且负反馈少"),
        "fresh_start": (6, "近期首次启动，历史负反馈不明显"),
        "active_mixed_memory": (4, "历史涨停活跃但反馈一般"),
        "neutral_memory": (4, "涨停记忆中性"),
        "poor_limit_memory": (1, "历史涨停后负反馈偏多"),
    }
    return scores.get(state, scores["neutral_memory"])


def score_volatility_compression(state: str) -> tuple[float, str]:
    scores = {
        "compression_breakout": (10, "波动压缩后放量突破，启动质量较高"),
        "normal_breakout": (7, "突破有效，但压缩结构不够充分"),
        "compressed_not_breakout": (5, "波动压缩明显，但尚未完成有效突破"),
        "neutral_volatility": (4, "波动结构中性"),
        "wide_range_breakout": (3, "大区间震荡后的突破，持续性需要确认"),
        "volatility_expansion_high": (1, "高位波动扩张，分歧和兑现风险上升"),
    }
    return scores.get(state, scores["neutral_volatility"])


def score_chip_pressure(state: str) -> tuple[float, str]:
    scores = {
        "pressure_cleared": (10, "放量突破主要历史压力区，上方抛压较轻"),
        "low_overhead_pressure": (8, "上方历史成交压力较轻"),
        "neutral_pressure": (5, "上方压力中性"),
        "near_pressure_zone": (2, "上方5%附近存在较重筹码压力"),
        "heavy_overhead_pressure": (2, "上方历史成交压力较重"),
        "failed_at_pressure": (0, "触及压力区后出现明显上影或分歧"),
    }
    return scores.get(state, scores["neutral_pressure"])


def score_gap_structure(state: str) -> tuple[float, str]:
    scores = {
        "gap_and_breakout": (5, "跳空强势并突破区间，资金重定价意愿强"),
        "strong_gap_hold": (4, "跳空高开且缺口未补，日内承接较强"),
        "gap_filled_then_limit": (3, "缺口回补后仍能封板，承接尚可"),
        "neutral_gap": (2, "缺口结构中性"),
        "high_gap_exhaustion": (0, "高位连续缺口叠加放量，衰竭风险上升"),
    }
    return scores.get(state, scores["neutral_gap"])


def score_trend_efficiency(state: str) -> tuple[float, str]:
    scores = {
        "efficient_rising": (8, "趋势推进效率高，低点和高点持续抬升"),
        "grinding_breakout": (6, "缓慢爬升后突破，资金推进较稳"),
        "neutral_efficiency": (4, "趋势效率中性"),
        "choppy_rising": (2, "上涨来自较大震荡，合力稳定性一般"),
        "unstable_extension": (0, "高位剧烈波动，趋势延续质量较差"),
    }
    return scores.get(state, scores["neutral_efficiency"])


def score_candle_context(state: str) -> tuple[float, str]:
    scores = {
        "shrink_pullback_breakout": (3, "涨停前缩量回踩后突破，筹码沉淀较好"),
        "bullish_engulf_context": (3, "反包前一日弱K，承接修复较强"),
        "strong_multi_day_close": (2, "近三日收盘位置持续偏强"),
        "neutral_candle_context": (1, "多日K线组合中性"),
        "multi_day_pressure": (0, "近几日连续上影或高分歧，抛压未消化"),
    }
    return scores.get(state, scores["neutral_candle_context"])


def score_kline_risk(metrics: dict[str, Any], cycle_phase: str, factor_states: dict[str, str]) -> tuple[list[str], float, str]:
    flags: list[str] = []
    penalty = 0.0
    ret20 = metrics.get("return_20d_pct") or 0.0
    amount_ratio = metrics.get("amount_ratio_20d") or 0.0
    distance_ma5 = metrics.get("distance_to_ma5_pct") or 0.0
    upper_shadow = metrics.get("upper_shadow_pct") or 0.0
    failed20 = metrics.get("failed_limit_count_20d") or 0

    if cycle_phase == "exhaustion":
        flags.append("高位衰竭")
        penalty -= 10
    if cycle_phase == "downtrend_noise":
        flags.append("趋势未扭转")
        penalty -= 8
    if amount_ratio >= 5:
        flags.append("爆量诱多")
        penalty -= 8
    if distance_ma5 >= 12:
        flags.append("远离均线")
        penalty -= 6
    if failed20 >= 3:
        flags.append("历史股性差")
        penalty -= 6
    if factor_states.get("chip_pressure") in {"near_pressure_zone", "heavy_overhead_pressure", "failed_at_pressure"}:
        flags.append("上方压力重")
        penalty -= 6
    if factor_states.get("gap_structure") == "high_gap_exhaustion":
        flags.append("缺口衰竭")
        penalty -= 7
    if factor_states.get("trend_efficiency") == "unstable_extension":
        flags.append("趋势效率差")
        penalty -= 5
    if factor_states.get("candle_context") == "multi_day_pressure":
        flags.append("连续抛压")
        penalty -= 4
    if ret20 >= 45 and upper_shadow >= 3:
        if "高位衰竭" not in flags:
            flags.append("高位衰竭")
        penalty -= 5
    if metrics.get("row_count", 0) < 60:
        flags.append("K线数据不足")
        penalty -= 3

    penalty = max(penalty, -35)
    if not flags:
        return [], 0.0, "未发现显著K线风险"
    return unique_strings(flags), penalty, "；".join(unique_strings(flags))


def build_probability_caps(
    metrics: dict[str, Any],
    cycle_phase: str,
    factor_states: dict[str, str],
    risk_flags: list[str],
) -> dict[str, Any]:
    caps: list[tuple[float, str]] = []
    if cycle_phase == "exhaustion" or "高位衰竭" in risk_flags:
        caps.append((18.0, "高位衰竭，次日收盘封住涨停的概率需要硬降"))
    if cycle_phase == "downtrend_noise" or "趋势未扭转" in risk_flags:
        caps.append((15.0, "均线空头或趋势未扭转，单日涨停持续性弱"))
    if factor_states.get("chip_pressure") == "failed_at_pressure":
        caps.append((20.0, "触及上方压力区后出现明显分歧"))
    elif factor_states.get("chip_pressure") in {"near_pressure_zone", "heavy_overhead_pressure"}:
        caps.append((25.0, "上方5%或中期历史成交压力较重"))
    if factor_states.get("gap_structure") == "high_gap_exhaustion":
        caps.append((20.0, "高位连续缺口叠加放量，容易一致转分歧"))
    if "历史股性差" in risk_flags:
        caps.append((22.0, "历史涨停后负反馈偏多"))
    if metrics.get("row_count", 0) < 40:
        caps.append((30.0, "K线历史不足40日，阶段判断置信度较低"))
    if not caps:
        return {
            "close_limit_probability_cap_pct": None,
            "reason": "",
        }
    cap, reason = min(caps, key=lambda item: item[0])
    return {
        "close_limit_probability_cap_pct": cap,
        "reason": reason,
    }


def estimate_limit_probabilities(
    kline_score: float,
    cycle_phase: str,
    factor_states: dict[str, str],
    probability_caps: dict[str, Any],
) -> dict[str, float]:
    raw_close = 6.0 + 74.0 / (1.0 + math.exp(-(kline_score - 66.0) / 9.0))
    touch = raw_close + 8.0
    tradable = raw_close
    promotion = raw_close

    if cycle_phase in {"base_breakout", "launch_confirm"}:
        raw_close += 3.0
        promotion += 4.0
    elif cycle_phase == "acceleration":
        touch += 8.0
        tradable -= 10.0
        promotion -= 3.0
    elif cycle_phase in {"high_extension", "exhaustion", "downtrend_noise"}:
        raw_close -= 6.0
        touch -= 3.0
        tradable -= 8.0
        promotion -= 8.0

    if factor_states.get("volatility_compression") == "compression_breakout":
        raw_close += 4.0
        promotion += 4.0
    if factor_states.get("chip_pressure") in {"near_pressure_zone", "heavy_overhead_pressure", "failed_at_pressure"}:
        raw_close -= 5.0
        promotion -= 5.0
    if factor_states.get("trend_efficiency") == "efficient_rising":
        raw_close += 2.0
    if factor_states.get("gap_structure") == "high_gap_exhaustion":
        raw_close -= 5.0
        tradable -= 5.0

    raw_close = clamp_pct(raw_close)
    cap = probability_caps.get("close_limit_probability_cap_pct")
    close = min(raw_close, float(cap)) if cap is not None else raw_close
    return {
        "raw_close_limit_probability_pct": round(raw_close, 2),
        "close_limit_probability_pct": round(clamp_pct(close), 2),
        "touch_limit_probability_pct": round(clamp_pct(max(touch, close)), 2),
        "tradable_board_probability_pct": round(clamp_pct(min(tradable, close)), 2),
        "promotion_probability_pct": round(clamp_pct(min(promotion, close + 5.0)), 2),
    }


def normalize_kline_rows(rows: list[dict[str, Any]], trade_date: str) -> list[dict[str, Any]]:
    normalized = []
    for row in rows:
        row_date = normalize_date(row.get("trade_date") or row.get("date") or row.get("datetime"))
        if not row_date or row_date > trade_date:
            continue
        close = to_float(row.get("close") or row.get("收盘"))
        high = to_float(row.get("high") or row.get("最高"))
        low = to_float(row.get("low") or row.get("最低"))
        open_price = to_float(row.get("open") or row.get("开盘"))
        if close is None or high is None or low is None or open_price is None:
            continue
        normalized.append(
            {
                "trade_date": row_date,
                "open": open_price,
                "high": high,
                "low": low,
                "close": close,
                "volume": to_float(row.get("volume") or row.get("vol") or row.get("成交量")) or 0.0,
                "amount": to_float(row.get("amount") or row.get("amount_yuan") or row.get("成交额")) or 0.0,
                "turnover_pct": to_float(row.get("turnover_pct") or row.get("换手率")),
                "change_pct": to_float(row.get("change_pct") or row.get("涨跌幅")),
                "is_limit_up": parse_bool(row.get("is_limit_up")),
            }
        )
    normalized.sort(key=lambda item: item["trade_date"])
    return normalized


def build_limit_flags(rows: list[dict[str, Any]]) -> list[bool]:
    flags = []
    for index, row in enumerate(rows):
        if row.get("is_limit_up"):
            flags.append(True)
            continue
        change_pct = row.get("change_pct")
        if change_pct is None and index > 0:
            change_pct = pct_change(row.get("close"), rows[index - 1].get("close"))
        flags.append(bool(change_pct is not None and change_pct >= 9.5))
    return flags


def build_daily_change_pcts(closes: list[float]) -> list[float]:
    changes = []
    for index in range(1, len(closes)):
        changes.append(pct_change(closes[index], closes[index - 1]) or 0.0)
    return changes


def build_close_positions(rows: list[dict[str, Any]]) -> list[float]:
    result = []
    for row in rows:
        high = row.get("high") or 0.0
        low = row.get("low") or 0.0
        close = row.get("close") or 0.0
        result.append((close - low) / (high - low) if high > low else 1.0)
    return result


def build_upper_shadow_pcts(rows: list[dict[str, Any]]) -> list[float]:
    result = []
    for index, row in enumerate(rows):
        previous_close = rows[index - 1]["close"] if index > 0 else row.get("open")
        value = pct_ratio(row.get("high", 0.0) - max(row.get("open", 0.0), row.get("close", 0.0)), previous_close)
        result.append(value or 0.0)
    return result


def build_true_range_pcts(rows: list[dict[str, Any]]) -> list[float]:
    result = []
    for index, row in enumerate(rows):
        previous_close = rows[index - 1]["close"] if index > 0 else row.get("close")
        high = row.get("high") or 0.0
        low = row.get("low") or 0.0
        true_range = max(
            high - low,
            abs(high - previous_close) if previous_close else 0.0,
            abs(low - previous_close) if previous_close else 0.0,
        )
        result.append(pct_ratio(true_range, previous_close) or 0.0)
    return result


def range_width_pct(rows: list[dict[str, Any]]) -> float | None:
    if not rows:
        return None
    lows = [row.get("low") or 0.0 for row in rows if row.get("low")]
    highs = [row.get("high") or 0.0 for row in rows if row.get("high")]
    if not lows or not highs:
        return None
    low = min(lows)
    high = max(highs)
    return pct_change(high, low)


def count_compression_days(rows: list[dict[str, Any]], threshold_pct: float = 4.0) -> int:
    count = 0
    for index, row in enumerate(rows):
        previous_close = rows[index - 1]["close"] if index > 0 else row.get("open")
        amplitude = pct_ratio((row.get("high") or 0.0) - (row.get("low") or 0.0), previous_close) or 0.0
        if amplitude <= threshold_pct:
            count += 1
    return count


def overhead_pressure_ratio(rows: list[dict[str, Any]], close: float) -> float | None:
    amounts = [row.get("amount") or 0.0 for row in rows]
    total = sum(amounts)
    if total <= 0:
        return None
    overhead = sum(row.get("amount") or 0.0 for row in rows if (row.get("close") or 0.0) > close)
    return overhead / total


def nearby_pressure_ratio(rows: list[dict[str, Any]], close: float, pct_above: float) -> float | None:
    amounts = [row.get("amount") or 0.0 for row in rows]
    total = sum(amounts)
    if total <= 0:
        return None
    upper = close * (1.0 + pct_above / 100.0)
    nearby = sum(row.get("amount") or 0.0 for row in rows if close < (row.get("close") or 0.0) <= upper)
    return nearby / total


def nearest_pressure_distance_pct(rows: list[dict[str, Any]], close: float) -> float | None:
    distances = [pct_change(row.get("close"), close) for row in rows if (row.get("close") or 0.0) > close]
    distances = [value for value in distances if value is not None]
    if not distances:
        return None
    return min(distances)


def count_gap_opens(rows: list[dict[str, Any]], threshold_pct: float = 2.0) -> int:
    count = 0
    for index in range(1, len(rows)):
        gap = pct_change(rows[index].get("open"), rows[index - 1].get("close")) or 0.0
        if gap >= threshold_pct:
            count += 1
    return count


def trend_efficiency(closes: list[float], change_pcts: list[float]) -> float | None:
    if len(closes) < 2:
        return None
    net = abs(pct_change(closes[-1], closes[0]) or 0.0)
    path = sum(abs(value) for value in change_pcts)
    if path <= 0:
        return None
    return net / path * 100.0


def count_higher_values(values: list[float]) -> int:
    return sum(1 for index in range(1, len(values)) if values[index] > values[index - 1])


def count_close_above_ma(closes: list[float], window: int) -> int:
    count = 0
    for end in range(len(closes), 0, -1):
        ma = moving_average(closes[:end], window)
        if ma is None or closes[end - 1] < ma:
            break
        count += 1
    return count


def max_drawdown_pct(values: list[float]) -> float | None:
    if not values:
        return None
    peak = values[0]
    max_drawdown = 0.0
    for value in values:
        peak = max(peak, value)
        if peak:
            max_drawdown = max(max_drawdown, (peak / value - 1.0) * 100.0)
    return max_drawdown


def volume_shrank_before_current(volumes: list[float]) -> bool:
    if len(volumes) < 8:
        return False
    pre3 = average(volumes[-4:-1]) or 0.0
    pre20 = average(volumes[-21:-1]) or average(volumes[:-1]) or 0.0
    return bool(pre20 and pre3 <= pre20 * 0.75)


def moving_average(values: list[float], window: int) -> float | None:
    if len(values) < window:
        return None
    return sum(values[-window:]) / window


def average(values: list[float | None]) -> float | None:
    clean = [float(value) for value in values if value not in (None, "")]
    if not clean:
        return None
    return sum(clean) / len(clean)


def return_over_period(closes: list[float], days: int) -> float:
    if len(closes) <= days or closes[-days - 1] == 0:
        return 0.0
    return (closes[-1] / closes[-days - 1] - 1) * 100


def pct_change(value: float | None, base: float | None) -> float | None:
    if value is None or base in (None, 0):
        return None
    return (value / base - 1) * 100


def pct_ratio(value: float | None, base: float | None) -> float | None:
    if value is None or base in (None, 0):
        return None
    return value / base * 100


def ratio(value: float | None, base: float | None) -> float | None:
    if value is None or base in (None, 0):
        return None
    return value / base


def price_position(close: float, low: float, high: float) -> float:
    if high <= low:
        return 50.0
    return (close - low) / (high - low) * 100


def classify_ma_alignment(ma5: float | None, ma10: float | None, ma20: float | None) -> str:
    if ma5 is None or ma10 is None or ma20 is None:
        return "unknown"
    if ma5 > ma10 > ma20:
        return "bullish"
    if ma5 < ma10 < ma20:
        return "bearish"
    return "mixed"


def days_since_previous_true(flags: list[bool]) -> int | None:
    if len(flags) <= 1:
        return None
    for offset, flag in enumerate(reversed(flags[:-1]), start=1):
        if flag:
            return offset
    return None


def count_failed_limit_rows(rows: list[dict[str, Any]], limit: int) -> int:
    recent = rows[-limit:] if limit else rows
    return sum(1 for row in recent if (to_float(row.get("failed_open_count")) or 0) > 0)


def promotion_rate(rows: list[dict[str, Any]]) -> float | None:
    if not rows:
        return None
    promoted = sum(1 for row in rows if parse_bool(row.get("is_promoted")))
    return promoted / len(rows) * 100


def normalize_code(value: Any) -> str:
    if value in (None, ""):
        return ""
    return str(value).strip().zfill(6)[-6:]


def normalize_date(value: Any) -> str:
    if value in (None, ""):
        return ""
    text = str(value).strip()
    if " " in text:
        text = text.split(" ", 1)[0]
    if "T" in text:
        text = text.split("T", 1)[0]
    compact = text.replace("-", "").replace("/", "")
    if len(compact) >= 8 and compact[:8].isdigit():
        return f"{compact[:4]}-{compact[4:6]}-{compact[6:8]}"
    return text


def to_float(value: Any) -> float | None:
    if value in (None, "", "-", "None"):
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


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


def time_as_int(value: Any) -> int:
    text = format_hhmmss(value)
    if not text:
        return 240000
    try:
        return int(text)
    except ValueError:
        return 240000


def round_or_none(value: float | None, digits: int = 4) -> float | None:
    if value is None:
        return None
    return round(value, digits)


def clamp_pct(value: float) -> float:
    return max(0.0, min(100.0, value))


def count_by_key(rows: list[dict[str, Any]], key: str) -> dict[str, int]:
    result: dict[str, int] = {}
    for row in rows:
        value = str(row.get(key) or "")
        result[value] = result.get(value, 0) + 1
    return result


def merge_risk_flags(*groups) -> list[str]:
    result = []
    for group in groups:
        for flag in group or []:
            if flag and flag not in result:
                result.append(flag)
    return result


def unique_strings(values: list[str]) -> list[str]:
    result = []
    for value in values:
        if value and value not in result:
            result.append(value)
    return result
