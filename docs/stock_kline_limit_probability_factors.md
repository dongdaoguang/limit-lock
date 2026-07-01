# 个股 K 线封板概率因子研究

本文档用于设计 `StockKlineAnalysis` 的因子体系。目标不是泛泛地做技术分析，而是服务于一个明确问题：

> 在市场周期和题材初筛之后，仅从个股自身 K 线、量价结构和历史股性出发，判断这只股票明天继续封板的概率。

这里的“封板概率”建议拆成三个目标：

| 目标 | 含义 | 用途 |
| --- | --- | --- |
| `touch_limit_probability` | 明天盘中触及涨停价的概率 | 判断个股攻击性 |
| `close_limit_probability` | 明天收盘仍封住涨停的概率 | 核心目标 |
| `promotion_probability` | 明天晋级成功概率，首板为 1 进 2，二板为 2 进 3 | 连板策略目标 |

K 线分析不应该替代市场周期和题材选择。正确顺序是：

```text
MarketCycle / ThemeSelection / 当日涨停质量
  -> 初筛候选股
  -> StockKlineAnalysis 判断个股自身周期
  -> 合成最终分数和封板概率
```

## 1. 核心判断框架

预测个股封板概率，不能只问“这个图形好不好看”，而要问五个更精确的问题：

1. **阶段**：它处于启动、主升、加速、分歧、衰竭，还是反抽。
2. **位置**：它是在低位平台突破、中位主升，还是高位过度延伸。
3. **量价**：今天的成交量和换手是健康确认，还是爆量分歧、缩量一致、量能不足。
4. **记忆**：这只股票过去涨停后的次日反馈如何，是否有活跃股性。
5. **风险**：是否远离均线、高位爆量、上影线重、趋势未扭转、历史经常大面。

K 线因子的本质是识别“资金当下处在什么状态”：

- 刚开始建仓和点火。
- 已经形成合力。
- 进入加速一致。
- 分歧后仍能承接。
- 高位开始衰竭。
- 下跌趋势里的短暂反抽。

不同状态下，同样一个涨停，含义完全不同。

## 2. 数据口径

第一版建议至少使用最近 120 个交易日的日 K。

标准字段：

```text
trade_date
open
high
low
close
volume
amount
turnover_pct
limit_up_price
limit_down_price
```

数据源优先级：

| 优先级 | 数据源 | 用途 |
| ---: | --- | --- |
| 1 | mootdx 日 K | 开高低收、成交量、成交额 |
| 2 | 百度股市通 K 线 | mootdx 不可用时兜底，直接提供 MA5/10/20 |
| 3 | 腾讯财经 | 实时价、涨跌停价、市值、换手、量比 |
| 4 | 本地每日涨停池/炸板池/反馈表 | 涨停记忆、炸板记忆、次日反馈 |

注意事项：

- 不使用未来数据。
- 复权口径要固定。短线涨停分析建议优先用不复权或前复权保持连续性，但涨跌停价校验必须用真实交易价格。
- 涨停日的成交额、换手、封板时间、炸板次数来自涨停池，不要用日 K 自己猜。
- 次日是否封板的标签，只能在次日收盘后回填。

## 3. 因子总览

建议把 K 线因子分为七组：

| 因子组 | 作用 | 建议权重 |
| --- | --- | ---: |
| `cycle_phase` | 判断个股自身周期阶段 | 25 |
| `trend_structure` | 判断趋势和均线结构 | 15 |
| `price_position` | 判断当前位置是否有空间或过热 | 15 |
| `volume_price` | 判断量价关系是否健康 | 20 |
| `limit_memory` | 判断历史涨停股性 | 15 |
| `candle_quality` | 判断当日 K 线形态质量 | 10 |
| `risk_penalty` | 高位衰竭、趋势未扭转等扣分 | -30 到 0 |

总分：

```text
kline_score =
  cycle_phase
  + trend_structure
  + price_position
  + volume_price
  + limit_memory
  + candle_quality
  + risk_penalty
```

## 4. 个股周期阶段因子

个股周期阶段是最重要的因子。很多技术指标只是阶段的投影，不要让指标堆叠掩盖阶段判断。

### 4.1 阶段定义

| 阶段 | 含义 | 对封板概率的影响 |
| --- | --- | --- |
| `base_breakout` | 底部或中期平台突破 | 正向，首板和 1 进 2 价值高 |
| `launch_confirm` | 启动确认 | 强正向，最适合候选 |
| `main_rising` | 主升阶段 | 正向，但要看是否过热 |
| `healthy_divergence` | 主升中的健康分歧 | 中正向，次日要看弱转强 |
| `acceleration` | 加速一致 | 对触板概率正向，对可买性和封住概率不一定正向 |
| `high_extension` | 高位延伸 | 中性偏负，容易一致转分歧 |
| `exhaustion` | 高位衰竭 | 强负向 |
| `rebound_only` | 超跌反抽 | 弱正向或中性，不适合高概率 |
| `downtrend_noise` | 下跌趋势噪音 | 负向 |
| `unknown` | 数据不足 | 保守处理 |

### 4.2 阶段识别因子

| 因子 | 计算 | 解释 |
| --- | --- | --- |
| `return_5d_pct` | 近 5 日涨幅 | 判断短线加速程度 |
| `return_10d_pct` | 近 10 日涨幅 | 判断启动和主升 |
| `return_20d_pct` | 近 20 日涨幅 | 判断是否高位延伸 |
| `return_60d_pct` | 近 60 日涨幅 | 判断中期位置 |
| `limit_up_count_20d` | 20 日涨停次数 | 判断涨停活跃度 |
| `days_since_last_limit_up` | 距上次涨停天数 | 判断是否首次启动或连续活跃 |
| `breakout_60d_high` | 是否突破 60 日高点 | 判断平台突破 |
| `drawdown_from_60d_high_pct` | 距 60 日高点回撤 | 判断是否仍在压力区 |
| `ma_alignment` | 均线排列 | 判断趋势阶段 |

### 4.3 阶段判断建议

`base_breakout`：

- 过去 20-60 日横盘或缓慢抬升。
- 今日涨停突破 20/60 日平台高点。
- 20 日涨幅不极端。
- 成交额放大但不爆量。

`launch_confirm`：

- 近 20 日首次或第二次涨停。
- MA5/10/20 开始多头或从缠绕转多头。
- 今日涨停封板质量较好。
- 价格位置没有严重过热。

`main_rising`：

- MA5/10/20 多头排列。
- 价格沿 MA5/10 上行。
- 涨停次数增加，但未出现爆量衰竭。
- 回调不破 MA10/20。

`healthy_divergence`：

- 上升途中放量换手。
- 盘中有分歧但收盘强。
- 没有跌破短期趋势。
- 次日必须由竞价确认弱转强。

`acceleration`：

- 连板、缩量、秒板或一字。
- 短期涨幅较大。
- 强度高，但买入可达性差。
- 如果后续首次大分歧，风险会急剧上升。

`exhaustion`：

- 20 日涨幅过大。
- 成交额极端放大。
- 长上影、反复炸板或尾盘勉强封住。
- 价格远离 MA5/10。
- 次日封板概率应设置硬上限。

## 5. 趋势结构因子

趋势结构决定个股是否处于可持续攻击状态。

| 因子 | 正向情况 | 负向情况 |
| --- | --- | --- |
| `ma5_gt_ma10_gt_ma20` | 多头排列 | 空头排列 |
| `ma20_slope` | MA20 走平向上 | MA20 下行 |
| `close_above_ma5_days` | 连续站上 MA5 | 反复跌破 MA5 |
| `distance_to_ma5_pct` | 与 MA5 距离适中 | 远离 MA5 |
| `distance_to_ma20_pct` | 刚脱离平台 | 远离 MA20 |
| `breakout_60d_high` | 放量突破 | 假突破后回落 |
| `trend_consistency_10d` | 近 10 日重心抬升 | 重心下移 |

需要注意：均线多头不是越强越好。价格远离均线过多时，继续封板概率可能不升反降，因为它意味着短期一致性太强，次日容易兑现。

## 6. 价格位置因子

价格位置判断“还有没有空间”和“是不是太高”。

| 因子 | 解释 |
| --- | --- |
| `price_position_120d_pct` | 当前价在 120 日区间中的分位 |
| `drawdown_from_120d_high_pct` | 距 120 日高点回撤 |
| `distance_to_recent_platform_high_pct` | 距平台高点距离 |
| `distance_to_ma20_pct` | 距 MA20 乖离 |
| `distance_to_ma60_pct` | 距 MA60 乖离 |
| `overhead_pressure_ratio` | 上方套牢压力，可用历史高成交区粗略估计 |

位置解释：

| 位置 | 含义 |
| --- | --- |
| 120 日 30%-60% 分位 | 低中位，若突破平台较好 |
| 120 日 60%-85% 分位 | 主升区，可接受 |
| 120 日 85% 以上 | 高位，需要降低概率 |
| 远离 MA20 超过阈值 | 短期过热，容易分歧 |
| 刚突破平台高点 | 正向，尤其适合首板和 1 进 2 |

## 7. 量价结构因子

量价是判断资金态度的核心。涨停本身只是价格结果，成交量和换手揭示的是资金是否真实接力。

### 7.1 成交额和量比

| 因子 | 解释 |
| --- | --- |
| `amount_ratio_5d` | 今日成交额 / 5 日均成交额 |
| `amount_ratio_20d` | 今日成交额 / 20 日均成交额 |
| `volume_ratio_20d` | 今日成交量 / 20 日均成交量 |
| `turnover_ratio_20d` | 今日换手 / 20 日平均换手 |
| `amount_percentile_60d` | 今日成交额在 60 日中的分位 |

大致判断：

| 量价状态 | 含义 |
| --- | --- |
| 温和放量 1.5-3 倍 | 健康突破，正向 |
| 适度缩量连板 | 一致性强，但注意可买性 |
| 极端放量 5 倍以上 | 分歧巨大，高位尤其危险 |
| 放量但封板弱 | 可能是诱多或资金兑现 |
| 缩量但非一字强板 | 可能缺少承接验证 |

### 7.2 换手

换手率不能只看绝对值，要结合市值和阶段。

| 情况 | 解读 |
| --- | --- |
| 小市值高换手 | 可能是筹码充分交换，也可能是资金分歧 |
| 中等市值适度换手 | 更适合接力 |
| 大市值低换手涨停 | 可能是机构/趋势资金共振 |
| 高位极高换手 | 衰竭风险上升 |
| 首板低换手秒板 | 强但次日买点依赖竞价和开板补量 |

## 8. K 线形态因子

日 K 形态不能单独决定封板概率，但对识别衰竭和分歧很有用。

| 因子 | 计算 | 解释 |
| --- | --- | --- |
| `body_pct` | `(close - open) / open` | 实体强度 |
| `upper_shadow_pct` | `(high - close) / close` | 上影线压力 |
| `lower_shadow_pct` | `(close - low) / close` | 承接力度 |
| `close_position_in_range` | `(close - low) / (high - low)` | 收盘在日内区间位置 |
| `amplitude_pct` | `(high - low) / previous_close` | 日内分歧 |

正向：

- 收盘接近最高价。
- 下影线承接后回封。
- 实体强、上影线短。

负向：

- 长上影。
- 高振幅但封板弱。
- 收盘勉强封住或接近开板。
- 高位爆量长上影。

## 9. 涨停记忆与历史股性因子

短线资金有记忆。历史上经常涨停后有溢价的股票，和经常涨停后大面的股票，不能同等对待。

| 因子 | 解释 |
| --- | --- |
| `limit_up_count_20d` | 近期活跃度 |
| `limit_up_count_60d` | 中期活跃度 |
| `failed_limit_count_20d` | 近期炸板频率 |
| `historical_next_day_premium_pct` | 历史涨停次日平均溢价 |
| `historical_close_limit_rate` | 历史涨停后次日收盘封板率 |
| `historical_touch_limit_rate` | 历史涨停后次日触板率 |
| `historical_big_loss_rate` | 涨停后次日大跌或大面频率 |
| `promotion_rate_after_first_board` | 首板后 1 进 2 成功率 |

股性分不能只看涨停次数。涨停次数多但次日负反馈重，应该扣分；涨停次数少但首次启动位置好，也可以给中高分。

## 10. 风险因子

以下风险对 `close_limit_probability` 有硬约束。

| 风险 | 触发条件 | 处理 |
| --- | --- | --- |
| `high_exhaustion` | 高位、爆量、长上影、远离均线 | 大幅扣分，概率设上限 |
| `downtrend_noise` | 均线空头中的单日涨停 | 不给高概率 |
| `extreme_extension` | 5/10/20 日涨幅极端 | 降低封住概率 |
| `fake_breakout` | 突破后回落或封板弱 | 降级 |
| `volume_blowoff` | 成交额极端放大 | 高位强扣分 |
| `poor_limit_memory` | 历史涨停后经常大面 | 扣分 |
| `insufficient_kline_data` | K 线不足 | 保守处理 |

建议硬上限：

| 条件 | `close_limit_probability` 上限 |
| --- | ---: |
| `cycle_phase=exhaustion` | 18% |
| `cycle_phase=downtrend_noise` | 15% |
| `kline_score < 45` | 20% |
| `poor_limit_memory` 且高位 | 22% |
| `volume_blowoff` 且远离 MA5 | 20% |

## 11. 因子交互

真正有效的不是单因子，而是组合。

### 11.1 正向组合

平台突破 + 题材强 + 健康放量：

```text
base_breakout
+ theme_status=pass
+ amount_ratio_20d in [1.5, 3.0]
+ close near high
=> 首板和 1 进 2 概率上调
```

主升中段 + 健康分歧 + 回封：

```text
main_rising
+ healthy_divergence
+ not far from MA10
+ failed_open_count <= 2
=> 次日看弱转强，竞价确认后概率上调
```

启动确认 + 历史股性好：

```text
launch_confirm
+ historical_next_day_premium_pct > 0
+ failed_limit_count_20d low
=> 封板概率上调
```

### 11.2 负向组合

高位延伸 + 爆量 + 反复开板：

```text
high_extension
+ amount_ratio_20d > 5
+ failed_open_count >= 3
=> 高位衰竭，封板概率硬降
```

下跌趋势 + 单日涨停 + 题材不强：

```text
downtrend_noise
+ theme_status != pass
=> 多数作为反抽，不进入核心候选
```

缩量加速 + 买不到 + 次日首次分歧：

```text
acceleration
+ very low turnover
+ one-line board
=> 触板概率高，但可交易性和封住概率需要竞价确认
```

## 12. 推荐评分输出

`StockKlineAnalysis` 输出：

```json
{
  "code": "002407",
  "name": "多氟多",
  "trade_date": "2026-06-30",
  "kline_score": 86,
  "cycle_phase": "launch_confirm",
  "trend_structure": "ma_bullish_breakout",
  "volume_price_state": "healthy_volume_breakout",
  "price_position_state": "platform_breakout",
  "limit_memory_state": "active_without_bad_memory",
  "component_scores": {
    "cycle_phase": 24,
    "trend_structure": 18,
    "price_position": 13,
    "volume_price": 18,
    "limit_memory": 12,
    "candle_quality": 8,
    "risk_penalty": -7
  },
  "risk_flags": [],
  "score_reasons": {
    "cycle_phase": "近20日首次启动并突破平台，属于启动确认",
    "volume_price": "成交额放大但未爆量，量价结构健康"
  }
}
```

## 13. 建模注意事项

### 13.1 防止数据泄露

- 预测明天封板，只能使用今天收盘前已经可得的数据。
- 历史涨停次日表现必须严格滞后计算。
- 回测时不能用未来是否进入题材白名单修正过去标签。

### 13.2 因子稳定性

优先使用稳定、可解释、跨年份有效的因子：

- 阶段。
- 价格位置。
- 均线趋势。
- 量价结构。
- 涨停记忆。
- 高位衰竭风险。

少用过拟合的复杂形态名称。K 线模块要像显微镜，不要像玄学词典。

### 13.3 分桶验证

后续要做分桶校准：

| 分桶 | 检查 |
| --- | --- |
| `kline_score >= 85` | 真实封板率是否明显更高 |
| `70 <= kline_score < 85` | 是否为主要候选区 |
| `55 <= kline_score < 70` | 是否只能观察 |
| `kline_score < 55` | 是否应大部分阻断 |
| `cycle_phase=launch_confirm` | 1 进 2 表现 |
| `cycle_phase=exhaustion` | 是否确实高风险 |

## 14. 最终建议

如果只能保留最重要的十个因子，我建议是：

1. `cycle_phase`
2. `price_position_120d_pct`
3. `return_20d_pct`
4. `breakout_60d_high`
5. `ma_alignment`
6. `distance_to_ma5_pct`
7. `amount_ratio_20d`
8. `turnover_ratio_20d`
9. `limit_up_count_60d`
10. `historical_next_day_premium_pct`

如果再加三个风险因子：

1. `high_exhaustion`
2. `volume_blowoff`
3. `poor_limit_memory`

这套因子体系的核心思想是：先识别个股自身周期，再判断量价是否确认，最后用历史股性和风险因子修正。对封板概率来说，“处在正确阶段”比“某个指标好看”更重要。
