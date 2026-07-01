# StockKlineAnalysis V2 优化方案

本文档是在现有 `StockKlineAnalysis` V1 基础上的优化设计。V1 已经完成了个股周期、均线趋势、量价状态、价格位置、涨停记忆、K 线质量和风险扣分的主体框架；V2 的目标不是简单增加指标数量，而是把日 K 线里对“次日封板概率”更有解释力的结构挖出来，让模块更像一个可复用的个股自身周期引擎。

核心观点：

> 日 K 线分析的关键不是识别某个单日形态，而是判断资金从压缩、试盘、突破、合力、加速、分歧到衰竭的状态迁移。

## 1. 优化目标

V2 需要解决四个问题：

1. **更准确地区分启动和衰竭**：同样是涨停，低位平台突破和高位爆量回封的次日封板概率完全不同。
2. **补足筹码压力和波动收敛维度**：V1 对“上方套牢盘”和“压缩后突破”的识别不足。
3. **让风险具备硬约束能力**：高位爆量、趋势未扭转、假突破等场景不能只靠小幅扣分处理。
4. **保持下游调用稳定**：现有 `kline_score`、`cycle_phase`、`component_scores`、`metrics`、`risk_flags` 继续保留，新增字段只能增强，不能破坏 `IntradayCandidates` 调用。

## 2. V1 现状与主要缺口

当前 V1 已覆盖：

| 已有能力 | 当前字段或逻辑 |
| --- | --- |
| 个股阶段 | `cycle_phase` |
| 均线趋势 | `ma_alignment`, `distance_to_ma5_pct`, `ma20_slope_pct` |
| 价格位置 | `price_position_120d_pct`, `drawdown_from_60d_high_pct` |
| 量价状态 | `amount_ratio_20d`, `volume_ratio_20d`, `turnover_ratio_20d` |
| 涨停记忆 | `limit_up_count_20d`, `limit_up_count_60d`, `historical_next_day_premium_pct` |
| 单日 K 线质量 | `upper_shadow_pct`, `body_pct`, `close_position_in_range` |
| 风险扣分 | `高位衰竭`, `趋势未扭转`, `爆量诱多`, `远离均线` |

V2 需要补的关键缺口：

| 缺口 | 为什么影响次日封板 |
| --- | --- |
| 波动压缩不足 | 压缩后的首次放量突破，往往比普通高位涨停更有晋级价值 |
| 缺口结构缺失 | 跳空高开不回补、跳空后长上影、连续跳空，对资金一致性含义不同 |
| 上方筹码压力缺失 | 价格接近历史密集成交区时，次日接力需要消化更大抛压 |
| 趋势效率缺失 | 同样 20 日涨幅，平滑主升和剧烈震荡的封板延续性不同 |
| 多日 K 线组合不足 | 单日强 K 不够，前 3-5 日是否连续抬高低点更重要 |
| 加速一致风险不够细 | 加速不一定差，但缩量加速后的首次放量分歧风险很高 |
| 硬上限不足 | 某些组合应直接限制最高概率，避免总分被其他强因子拉太高 |

## 3. V2 因子体系

V2 建议把日 K 因子扩展为十组。不是所有分组都必须独立暴露为最终分项，但都应该进入 `metrics` 和 `decision_trace`。

| 因子组 | 作用 | 对封板概率的核心影响 |
| --- | --- | --- |
| `cycle_phase` | 个股自身阶段 | 判断是否处在适合晋级的阶段 |
| `trend_structure` | 均线和趋势方向 | 判断上涨是否有持续结构 |
| `volume_price` | 成交额、成交量、换手 | 判断资金承接和分歧质量 |
| `price_position` | 区间位置和均线乖离 | 判断空间与过热程度 |
| `volatility_compression` | 波动收敛与突破 | 识别压缩后点火 |
| `chip_pressure` | 上方筹码压力 | 判断次日抛压阻力 |
| `gap_structure` | 跳空缺口质量 | 识别强一致或衰竭缺口 |
| `trend_efficiency` | 上涨效率和稳定性 | 区分平滑主升与乱涨乱跌 |
| `limit_memory` | 历史涨停反馈 | 判断股性与资金记忆 |
| `risk_constraints` | 风险硬约束 | 给封板概率设置上限 |

## 4. 新增核心指标

### 4.1 波动压缩与突破

压缩后突破是短线打板里非常重要的结构。它代表筹码在窄幅区间内完成交换，随后资金用涨停方式完成方向选择。

新增指标：

| 指标 | 计算建议 | 解释 |
| --- | --- | --- |
| `atr20_pct` | 20 日平均真实波幅 / 收盘价 | 当前波动水平 |
| `atr5_pct` | 5 日平均真实波幅 / 收盘价 | 短期波动水平 |
| `volatility_ratio_5_20` | `atr5_pct / atr20_pct` | 短期是否收敛 |
| `range_width_20d_pct` | 20 日高低点区间宽度 | 平台宽度 |
| `range_width_60d_pct` | 60 日高低点区间宽度 | 中期波动背景 |
| `compression_days_20d` | 近 20 日中振幅低于阈值天数 | 压缩持续时间 |
| `breakout_after_compression` | 压缩后突破 20/60 日高点 | 高价值启动信号 |

评分方向：

| 状态 | 判断 | 分数影响 |
| --- | --- | ---: |
| `compression_breakout` | 5 日 ATR 明显低于 20 日 ATR，今日放量突破 | 强正向 |
| `normal_breakout` | 突破但压缩不明显 | 中正向 |
| `wide_range_breakout` | 长期大幅震荡后突破 | 中性 |
| `volatility_expansion_high` | 高位波动急剧扩大 | 负向 |

### 4.2 上方筹码压力

日 K 无法精确还原真实筹码分布，但可以用历史成交额按价格区间近似估计上方压力。

新增指标：

| 指标 | 计算建议 | 解释 |
| --- | --- | --- |
| `overhead_pressure_ratio_60d` | 60 日内收盘价高于当前价的成交额 / 总成交额 | 上方套牢压力 |
| `overhead_pressure_ratio_120d` | 120 日口径 | 中期压力 |
| `nearby_pressure_ratio_5pct` | 当前价上方 5% 内的成交额占比 | 次日最直接压力 |
| `volume_price_pressure_above_pct` | 上方密集成交区距离当前价百分比 | 距离最近压力位 |
| `breakout_pressure_cleared` | 收盘是否越过主要压力区 | 突破是否有效 |

评分方向：

| 状态 | 判断 | 分数影响 |
| --- | --- | ---: |
| `pressure_cleared` | 放量涨停突破主要密集区 | 正向 |
| `low_overhead_pressure` | 当前价上方成交额占比低 | 正向 |
| `near_pressure_zone` | 上方 5% 内压力很重 | 负向 |
| `failed_at_pressure` | 触及压力位后长上影或炸板 | 强负向 |

### 4.3 缺口结构

缺口本质是资金愿意用更高价格重新定价。对打板来说，缺口有两面性：启动初期的强缺口有价值，高位连续缺口容易衰竭。

新增指标：

| 指标 | 计算建议 | 解释 |
| --- | --- | --- |
| `gap_open_pct` | 今日开盘 / 昨收 - 1 | 开盘一致性 |
| `gap_low_pct` | 今日最低 / 昨收 - 1 | 缺口是否回补 |
| `gap_filled` | 最低价是否回到昨收附近 | 缺口强弱 |
| `gap_count_5d` | 近 5 日跳空次数 | 连续一致风险 |
| `gap_exhaustion_signal` | 高位跳空后长上影/爆量 | 衰竭风险 |

评分方向：

| 状态 | 判断 | 分数影响 |
| --- | --- | ---: |
| `strong_gap_hold` | 跳空高开且全天不回补，收盘强 | 正向 |
| `gap_and_breakout` | 缺口叠加平台突破 | 强正向 |
| `gap_filled_then_limit` | 回补后再封板 | 中正向，说明承接好 |
| `high_gap_exhaustion` | 高位跳空、爆量、长上影 | 强负向 |

### 4.4 趋势效率

同样 20 日上涨 25%，如果一个股票几乎沿均线上行，另一个大起大落，次日封板概率不同。趋势效率用于衡量“资金推进是否顺畅”。

新增指标：

| 指标 | 计算建议 | 解释 |
| --- | --- | --- |
| `trend_efficiency_10d` | 10 日净涨幅 / 10 日绝对波动和 | 上涨效率 |
| `trend_efficiency_20d` | 20 日净涨幅 / 20 日绝对波动和 | 中短期效率 |
| `higher_low_count_10d` | 近 10 日低点抬高次数 | 承接是否增强 |
| `higher_high_count_10d` | 近 10 日高点抬高次数 | 攻击是否连续 |
| `close_above_ma5_days` | 连续站上 MA5 天数 | 主升连续性 |
| `pullback_to_ma10_count_20d` | 回踩 MA10 后收回次数 | 趋势承接质量 |

评分方向：

| 状态 | 判断 | 分数影响 |
| --- | --- | ---: |
| `efficient_rising` | 净涨幅高、回撤小、低点抬高 | 正向 |
| `grinding_breakout` | 小幅爬升后突破 | 正向 |
| `choppy_rising` | 涨幅来自剧烈震荡 | 中性偏负 |
| `unstable_extension` | 大涨大跌后高位封板 | 负向 |

### 4.5 多日 K 线组合

V1 的 `candle_quality` 更偏单日，V2 要看多日组合。封板概率高的票通常不是单日突然强，而是前几天已经出现资金试盘、承接、缩量调整或重心抬升。

新增指标：

| 指标 | 计算建议 | 解释 |
| --- | --- | --- |
| `pre_breakout_pullback_pct` | 涨停前 3-5 日最大回撤 | 启动前洗盘幅度 |
| `pre_breakout_volume_shrink` | 涨停前是否缩量 | 筹码沉淀 |
| `three_day_close_position_avg` | 近 3 日收盘位置均值 | 是否连续强收 |
| `three_day_upper_shadow_avg` | 近 3 日上影均值 | 连续抛压 |
| `last_negative_candle_absorbed` | 前一日阴线是否被涨停反包 | 反包质量 |

正向组合：

```text
 涨停前 3-5 日缩量回踩
+ 今日放量突破
+ 收盘接近最高
=> 启动质量高
```

负向组合：

```text
 近 3 日连续长上影
+ 今日高位爆量
+ 封板反复打开
=> 抛压未消化，次日封板概率降级
```

### 4.6 涨停路径与股性记忆增强

V1 已有 `limit_up_count_20d`、`limit_up_count_60d` 和历史次日反馈。V2 要进一步区分“涨停密度”和“涨停质量”。

新增指标：

| 指标 | 计算建议 | 解释 |
| --- | --- | --- |
| `limit_density_10d` | 近 10 日涨停次数 / 10 | 短期活跃密度 |
| `limit_density_20d` | 近 20 日涨停次数 / 20 | 中短期活跃密度 |
| `max_consecutive_limit_count_60d` | 60 日最大连板数 | 历史连板高度 |
| `days_since_first_recent_limit` | 本轮首次涨停距今 | 本轮行情阶段 |
| `failed_after_limit_rate_60d` | 涨停后炸板或大负反馈比例 | 股性风险 |
| `next_day_close_limit_rate` | 涨停次日收盘封板率 | 直接校准目标 |

注意：涨停多不是天然加分。应该区分：

| 类型 | 解释 | 处理 |
| --- | --- | --- |
| 首次启动 | 没有密集涨停，位置好 | 可给中高分 |
| 活跃股性好 | 涨停后经常有溢价 | 加分 |
| 涨停过密 | 高位一致过强 | 降低可买性和封住概率 |
| 负反馈频繁 | 经常冲高回落或大面 | 强扣分 |

## 5. V2 评分结构

建议保持 `kline_score` 仍为 0-100，便于下游继续使用。V2 的分项权重调整如下：

| 分项 | 权重 | 说明 |
| --- | ---: | --- |
| `cycle_phase` | 22 | 仍是核心，但不让单项过度主导 |
| `trend_structure` | 12 | 均线和趋势方向 |
| `volume_price` | 16 | 成交额、量比、换手和承接 |
| `price_position` | 10 | 空间和过热 |
| `volatility_compression` | 10 | 压缩后突破 |
| `chip_pressure` | 10 | 上方压力 |
| `trend_efficiency` | 8 | 上涨质量 |
| `gap_structure` | 5 | 缺口质量 |
| `limit_memory` | 12 | 股性和历史反馈 |
| `candle_context` | 5 | 多日 K 线组合 |
| `risk_penalty` | -35 到 0 | 风险扣分和硬约束 |

总分公式：

```text
kline_score_v2 =
  cycle_phase
  + trend_structure
  + volume_price
  + price_position
  + volatility_compression
  + chip_pressure
  + trend_efficiency
  + gap_structure
  + limit_memory
  + candle_context
  + risk_penalty
```

为兼容旧版本，输出字段仍使用 `kline_score`，同时新增：

```text
kline_model_version = "v2"
kline_score_v1_compatible = optional
```

## 6. 风险硬约束

V2 需要把部分高风险组合从“扣分”升级为“概率上限”。K 线模块本身不一定直接输出最终概率，但应输出 `probability_caps`，供候选股模块合成封板概率时使用。

建议规则：

| 条件 | 风险标签 | 建议封板概率上限 |
| --- | --- | ---: |
| 高位、爆量、长上影、远离 MA5 | `高位衰竭` | 18% |
| 均线空头且未突破中期压力 | `趋势未扭转` | 15% |
| 上方 5% 内压力极重且未有效突破 | `上方压力重` | 25% |
| 连续跳空后高位爆量 | `缺口衰竭` | 20% |
| 涨停后历史大负反馈频繁 | `历史股性差` | 22% |
| K 线不足 40 日 | `K线数据不足` | 30% |
| 极端加速但当日不可买 | `一致过强` | 不限制触板概率，限制可交易分 |

输出建议：

```json
{
  "risk_flags": ["远离均线", "上方压力重"],
  "probability_caps": {
    "close_limit_probability_cap_pct": 25,
    "reason": "上方5%内历史成交压力较重，且未完全突破"
  }
}
```

## 7. CSV 与决策链扩展

### 7.1 `stock_kline_analysis.csv` 新增字段

保留 V1 字段，并新增：

```text
kline_model_version
volatility_compression_state
chip_pressure_state
gap_structure_state
trend_efficiency_state
candle_context_state
volatility_compression_score
chip_pressure_score
gap_structure_score
trend_efficiency_score
candle_context_score
atr5_pct
atr20_pct
volatility_ratio_5_20
range_width_20d_pct
range_width_60d_pct
compression_days_20d
breakout_after_compression
overhead_pressure_ratio_60d
overhead_pressure_ratio_120d
nearby_pressure_ratio_5pct
volume_price_pressure_above_pct
gap_open_pct
gap_low_pct
gap_filled
gap_count_5d
trend_efficiency_10d
trend_efficiency_20d
higher_low_count_10d
higher_high_count_10d
three_day_close_position_avg
three_day_upper_shadow_avg
probability_cap_pct
probability_cap_reason
```

### 7.2 `stock_kline_analysis_decision_trace.csv` 新增记录

每个新增分项都应该写入决策追踪：

```text
trade_date
code
name
factor_group
factor_name
raw_value
score_delta
state
reason
```

示例：

```text
2026-06-30,603928,兴业股份,chip_pressure,overhead_pressure_ratio_60d,0.12,+8,low_overhead_pressure,上方60日成交压力较轻
2026-06-30,603928,兴业股份,risk_constraints,distance_to_ma5_pct,16.2,-6,far_from_ma5,短期远离MA5，次日分歧风险上升
```

## 8. 下游调用契约

`IntradayCandidates` 调用时继续使用：

```python
analysis_by_code[code]["kline_score"]
analysis_by_code[code]["cycle_phase"]
analysis_by_code[code]["risk_flags"]
analysis_by_code[code]["component_scores"]
analysis_by_code[code]["metrics"]
```

V2 新增可选字段：

```python
analysis_by_code[code]["kline_model_version"]
analysis_by_code[code]["factor_states"]
analysis_by_code[code]["probability_caps"]
analysis_by_code[code]["score_explain"]
```

候选股最终分建议：

```text
candidate_score =
  preliminary_score * 0.50
  + kline_score * 0.50
```

封板概率合成建议：

```text
raw_close_limit_probability =
  sigmoid(candidate_score校准值)

final_close_limit_probability =
  min(raw_close_limit_probability, close_limit_probability_cap_pct)
```

注意：如果 `cycle_phase=acceleration`，不应简单降低触板概率。加速一致通常触板概率高，但买入可达性低、首次分歧风险高。因此后续候选股模块最好拆成：

| 概率 | 含义 |
| --- | --- |
| `touch_limit_probability` | 明天触及涨停概率 |
| `close_limit_probability` | 明天收盘封住概率 |
| `tradable_board_probability` | 有可参与打板机会且能封住的概率 |

## 9. 实现步骤

### Phase 1：纯指标增强

目标：先只增加指标，不改变总评分结论。

修改点：

1. 在 `build_kline_metrics()` 中新增 ATR、波动压缩、筹码压力、缺口、趋势效率、多日 K 线组合指标。
2. 新增纯函数：
   - `average_true_range_pct()`
   - `range_width_pct()`
   - `count_compression_days()`
   - `overhead_pressure_ratio()`
   - `nearby_pressure_ratio()`
   - `trend_efficiency()`
   - `count_higher_lows()`
   - `count_higher_highs()`
3. 增加单元测试，保证指标计算不使用未来数据。

验收：

- 旧测试全部通过。
- `metrics` 中出现新增字段。
- `kline_score` 暂时不变或只做极小变化。

### Phase 2：新增状态分类和分项分数

目标：让新增指标进入评分。

修改点：

1. 新增分类函数：
   - `classify_volatility_compression_state()`
   - `classify_chip_pressure_state()`
   - `classify_gap_structure_state()`
   - `classify_trend_efficiency_state()`
   - `classify_candle_context_state()`
2. 调整 `score_components()`，加入 V2 分项。
3. 在 `StockKlineAnalysisResult` 中新增可选状态字段或统一放入 `factor_states`。

验收：

- 平台压缩突破样本评分上调。
- 高位压力区长上影样本评分下调。
- 上方压力重但其他因子强的样本不会被打到过高分。

### Phase 3：风险硬约束

目标：输出 `probability_caps`，供候选股模块使用。

修改点：

1. 新增 `build_probability_caps(metrics, states, risk_flags)`。
2. 高位衰竭、上方压力、缺口衰竭、趋势未扭转等组合进入硬约束。
3. `result.json` 和 CSV 增加 `probability_cap_pct` 和 `probability_cap_reason`。

验收：

- 风险场景即使 `kline_score` 较高，也能输出概率上限。
- 无明显风险时不输出硬上限，或输出 `null`。

### Phase 4：CSV 决策过程增强

目标：让每个新增因子都可复盘。

修改点：

1. `stock_kline_analysis_decision_trace.csv` 增加新增因子记录。
2. 每个状态分类都写清楚触发原因。
3. `manifest.json` 记录 `kline_model_version=v2`。

验收：

- 单只股票可以从 CSV 看出“为什么加分、为什么扣分、为什么设置概率上限”。

### Phase 5：样本回放与校准

目标：用历史样本检查 V2 是否比 V1 更符合直觉。

建议回放样本：

| 样本类型 | 预期 |
| --- | --- |
| 低位平台压缩后首板 | V2 高于 V1 |
| 主升中段健康换手板 | V2 维持高分 |
| 缩量加速连板 | 触板强，但可交易风险提示增强 |
| 高位爆量长上影回封 | V2 明显低于 V1 |
| 上方密集压力区涨停 | V2 下调，并提示压力 |
| 均线空头单日涨停 | 维持低分和硬上限 |

## 10. 测试计划

新增单元测试：

| 测试 | 目标 |
| --- | --- |
| `test_metrics_detect_volatility_compression_breakout` | 识别压缩后突破 |
| `test_metrics_estimate_overhead_pressure` | 估算上方筹码压力 |
| `test_metrics_detect_gap_hold_and_gap_fill` | 识别缺口不补和缺口回补 |
| `test_scores_compression_breakout_higher_than_plain_breakout` | 压缩突破加分 |
| `test_penalizes_heavy_overhead_pressure` | 上方压力扣分 |
| `test_caps_high_gap_exhaustion_probability` | 高位缺口衰竭触发概率上限 |
| `test_trend_efficiency_distinguishes_smooth_and_choppy_rise` | 区分平滑上涨和震荡上涨 |
| `test_v2_output_keeps_downstream_contract` | 保证下游契约兼容 |

回归测试：

```text
PYTHONPATH=src python3 -m unittest tests.test_stock_kline_analysis tests.test_stock_kline_analysis_job
PYTHONPATH=src python3 -m unittest discover tests
```

## 11. 暂不纳入 V2 的内容

以下内容很重要，但不建议混进本次日 K V2：

| 内容 | 原因 | 后续归属 |
| --- | --- | --- |
| 分时走势 | 数据频率不同，容易让日 K 模块职责膨胀 | 独立 `StockIntradayAnalysis` |
| 封单金额和撤单 | 需要盘口或涨停池实时字段 | `IntradayCandidates` 或盘口模块 |
| 竞价强度 | 发生在次日，不属于收盘后日 K 预测 | `AuctionDecision` |
| 题材热度 | 已由题材模块负责 | `ThemeSelection` |
| 市场周期 | 已由周期模块负责 | `MarketCycle` |

V2 只做一件事：把个股自身日 K 周期判断做到足够细、足够可解释、足够方便下游复用。

## 12. 最终推荐落地顺序

优先级从高到低：

1. **波动压缩突破**：对启动阶段识别提升最大。
2. **上方筹码压力**：对过滤假突破和压力位涨停最有价值。
3. **趋势效率**：能区分主升质量，降低震荡乱涨票分数。
4. **多日 K 线组合**：增强启动前蓄势、反包和连续抛压判断。
5. **缺口结构**：作为加速和衰竭的辅助判断。
6. **概率硬上限**：避免风险票被其他强因子拉高。

如果只做第一轮代码优化，建议先实现：

```text
volatility_compression
chip_pressure
trend_efficiency
probability_caps
decision_trace 扩展
```

这四项最能提升封板概率预测的解释力，并且不依赖分时数据。
