# StockKlineAnalysis 个股 K 线周期评分模块设计

`StockKlineAnalysis` 是一个可复用的个股 K 线分析模块。它不判断题材，也不直接给买入建议，只回答一个问题：

> 从个股自身 K 线、量价结构和历史涨停记忆看，这只股票当前处于什么周期，是否适合进入次日打板候选。

它是 `IntradayCandidates` 的核心因子，也可以被后续 `AuctionDecision`、`SellDecision`、`RiskControl` 和复盘回测复用。

## 1. 模块定位

```text
StockKlineAnalysis
  输入：个股历史日 K + 当日涨停/炸板信息 + 历史涨停反馈
  输出：kline_score + cycle_phase + 分项分数 + 风险标签

IntradayCandidates
  初筛：市场周期 + 题材 + 当日封板质量
  复评：叠加 StockKlineAnalysis
  输出：最终候选分和封板概率
```

设计原则：

- K 线周期是独立判断，不应被题材热度覆盖。
- K 线模块只看个股自身结构，保持可复用。
- 候选股模块只对初筛后的 shortlist 拉 K 线，控制数据成本。
- K 线评分必须可解释，不能只输出一个黑箱分。

## 2. 数据源

优先级：

| 优先级 | 数据源 | 用途 |
| ---: | --- | --- |
| 1 | mootdx 日 K | 开高低收、成交量、成交额 |
| 2 | 百度股市通 K 线 | mootdx 不可用时兜底，直接提供 MA5/10/20 |
| 3 | 腾讯财经 | 今日涨跌停价、市值、换手、量比 |
| 4 | 本地涨停池历史 | 涨停记忆、炸板记录、次日反馈 |
| 5 | 东财日级资金流 | 可选增强，主力资金连续性 |

第一版至少需要最近 120 个交易日的日 K。若不足 60 个交易日，输出 `cycle_phase=unknown`，并打 `K线数据不足` 风险。

## 3. 输入输出

### 3.1 输入类

```python
@dataclass(frozen=True)
class StockKlineAnalysisInput:
    trade_date: str
    code: str
    name: str
    kline_rows: list[dict[str, Any]]
    current_limit_row: dict[str, Any] = field(default_factory=dict)
    historical_limit_rows: list[dict[str, Any]] = field(default_factory=list)
    previous_feedback_rows: list[dict[str, Any]] = field(default_factory=list)
    metadata: dict[str, Any] = field(default_factory=dict)
```

`kline_rows` 标准字段：

| 字段 | 含义 |
| --- | --- |
| `trade_date` | 交易日 |
| `open` | 开盘价 |
| `high` | 最高价 |
| `low` | 最低价 |
| `close` | 收盘价 |
| `volume` | 成交量 |
| `amount` | 成交额 |
| `turnover_pct` | 换手率，可选 |

### 3.2 输出类

```python
@dataclass(frozen=True)
class StockKlineAnalysisResult:
    trade_date: str
    code: str
    name: str
    kline_score: float
    cycle_phase: str
    trend_structure: str
    volume_price_state: str
    price_position_state: str
    limit_memory_state: str
    component_scores: dict[str, float]
    metrics: dict[str, Any]
    risk_flags: list[str]
    score_reasons: dict[str, str]
```

## 4. 核心指标

趋势和位置：

| 指标 | 含义 |
| --- | --- |
| `return_3d_pct` | 3 日涨幅 |
| `return_5d_pct` | 5 日涨幅 |
| `return_10d_pct` | 10 日涨幅 |
| `return_20d_pct` | 20 日涨幅 |
| `return_60d_pct` | 60 日涨幅 |
| `drawdown_from_60d_high_pct` | 距 60 日高点回撤 |
| `price_position_120d_pct` | 当前价在 120 日区间分位 |
| `breakout_60d_high` | 是否突破 60 日新高 |
| `close_above_ma5_days` | 连续站上 MA5 天数 |

均线：

| 指标 | 含义 |
| --- | --- |
| `ma5` | 5 日均线 |
| `ma10` | 10 日均线 |
| `ma20` | 20 日均线 |
| `ma60` | 60 日均线 |
| `ma_alignment` | `bullish` / `bearish` / `mixed` |
| `distance_to_ma5_pct` | 收盘价距离 MA5 |
| `distance_to_ma10_pct` | 收盘价距离 MA10 |
| `distance_to_ma20_pct` | 收盘价距离 MA20 |

量价：

| 指标 | 含义 |
| --- | --- |
| `amount_ratio_5d` | 今日成交额 / 5 日均成交额 |
| `amount_ratio_20d` | 今日成交额 / 20 日均成交额 |
| `volume_ratio_20d` | 今日成交量 / 20 日均成交量 |
| `turnover_ratio_20d` | 今日换手 / 20 日均换手 |
| `upper_shadow_pct` | 上影线占比 |
| `body_pct` | 实体涨幅 |
| `intraday_amplitude_pct` | 日内振幅 |

涨停记忆：

| 指标 | 含义 |
| --- | --- |
| `limit_up_count_20d` | 20 日涨停次数 |
| `limit_up_count_60d` | 60 日涨停次数 |
| `failed_limit_count_20d` | 20 日炸板次数 |
| `historical_next_day_premium_pct` | 历史涨停次日平均溢价 |
| `historical_promotion_rate_pct` | 历史首板后晋级率 |
| `bad_feedback_after_limit_rate_pct` | 涨停后次日大负反馈比例 |

## 5. 周期阶段

| 阶段 | 含义 | 高分条件 |
| --- | --- | --- |
| `base_breakout` | 平台突破 | 横盘后放量突破，价格位置不高 |
| `launch_confirm` | 启动确认 | 近 20 日首次强封，均线转多，量能健康 |
| `main_rising` | 主升阶段 | 多头排列，沿 MA5/10 上行，未爆量衰竭 |
| `healthy_divergence` | 健康分歧 | 上升途中放量换手，未破趋势，回封质量好 |
| `acceleration` | 加速一致 | 秒板/一字/缩量连板，强但买点苛刻 |
| `high_extension` | 高位延伸 | 短期涨幅大，仍未明显衰竭 |
| `exhaustion` | 高位衰竭 | 爆量、长上影、反复炸板、远离均线 |
| `rebound_only` | 超跌反抽 | 低位涨停但趋势未完全扭转 |
| `downtrend_noise` | 下跌噪音 | 均线空头，涨停未改变下降结构 |
| `unknown` | 数据不足 | K 线不足或字段异常 |

## 6. 评分框架

总分 100：

| 分项 | 权重 |
| --- | ---: |
| `cycle_phase` | 25 |
| `trend_structure` | 20 |
| `volume_price` | 20 |
| `price_position` | 15 |
| `limit_memory` | 15 |
| `kline_risk_penalty` | -20 到 0 |

### 6.1 cycle_phase

| 阶段 | 分数 |
| --- | ---: |
| `base_breakout` | 25 |
| `launch_confirm` | 24 |
| `main_rising` | 22 |
| `healthy_divergence` | 19 |
| `acceleration` | 16 |
| `high_extension` | 10 |
| `rebound_only` | 8 |
| `downtrend_noise` | 4 |
| `exhaustion` | 1 |
| `unknown` | 10 |

### 6.2 trend_structure

| 条件 | 分数 |
| --- | ---: |
| MA5 > MA10 > MA20，且 MA20 走平向上 | 20 |
| 突破 60 日新高，且站上 MA5/10/20 | 18 |
| 均线缠绕后放量突破 | 14 |
| 只站上短期均线，MA20/60 仍压制 | 9 |
| 均线空头排列中的单日涨停 | 4 |
| 涨停后仍低于 MA20 | 2 |

### 6.3 volume_price

| 条件 | 分数 |
| --- | ---: |
| 放量突破，成交额为 20 日均值 1.5-3 倍 | 20 |
| 连板中温和缩量，封板稳定 | 17 |
| 健康换手，成交额放大但未失控 | 16 |
| 缩量一字或秒板 | 12 |
| 放量过大，超过 20 日均值 5 倍 | 8 |
| 高位爆量且反复开板 | 3 |

### 6.4 price_position

| 条件 | 分数 |
| --- | ---: |
| 刚突破中期平台，处于 120 日 50%-80% 分位 | 15 |
| 突破 60 日新高但短期涨幅可控 | 13 |
| 主升中段，距离 MA10/20 不远 | 11 |
| 120 日高分位但未明显衰竭 | 8 |
| 20 日涨幅过大且远离 MA5/10 | 4 |
| 高位滞涨或长上影后再封板 | 2 |

### 6.5 limit_memory

| 条件 | 分数 |
| --- | ---: |
| 60 日内有活跃涨停记忆，历史次日溢价好，炸板率低 | 15 |
| 20 日内首次启动，历史没有明显负反馈 | 12 |
| 有涨停活跃度，但次日溢价一般 | 9 |
| 历史经常炸板或冲高回落 | 5 |
| 历史涨停后大面频繁 | 1 |

### 6.6 风险扣分

| 风险 | 扣分 |
| --- | ---: |
| `高位衰竭` | -10 |
| `趋势未扭转` | -8 |
| `爆量诱多` | -8 |
| `远离均线` | -6 |
| `历史股性差` | -6 |
| `涨停过密` | -5 |
| `K线数据不足` | -3 |

## 7. 输出文件

单独运行后创建：

```text
outputs/stock_kline_analysis_YYYYMMDD/
```

包含：

- `input.json`
- `result.json`
- `stock_kline_analysis.csv`
- `stock_kline_analysis_decision_trace.csv`
- `manifest.json`
- `run_stock_kline_analysis.log`

`stock_kline_analysis.csv` 字段建议：

```text
trade_date
code
name
kline_score
cycle_phase
trend_structure
volume_price_state
price_position_state
limit_memory_state
cycle_phase_score
trend_structure_score
volume_price_score
price_position_score
limit_memory_score
kline_risk_penalty
return_5d_pct
return_10d_pct
return_20d_pct
return_60d_pct
price_position_120d_pct
drawdown_from_60d_high_pct
amount_ratio_20d
limit_up_count_20d
limit_up_count_60d
failed_limit_count_20d
risk_flags
score_reasons
```

## 8. 缓存设计

建议缓存历史 K 线：

```text
outputs/kline_cache/YYYYMMDD/{code}.csv
```

规则：

- 同一交易日重复运行优先读缓存。
- `--refresh-kline-cache` 强制重拉。
- 每只股票独立文件，避免单票失败影响整批。
- K 线数据字段标准化后再缓存，不缓存接口原始结构。

## 9. 测试

单元测试：

| 测试 | 场景 |
| --- | --- |
| `test_detects_base_breakout` | 平台突破识别 |
| `test_detects_launch_confirm` | 启动确认识别 |
| `test_detects_main_rising` | 主升识别 |
| `test_detects_exhaustion` | 高位衰竭识别 |
| `test_detects_downtrend_noise` | 下跌噪音识别 |
| `test_scores_volume_price_healthy_breakout` | 健康放量突破评分 |
| `test_penalizes_extreme_volume_high_position` | 高位爆量扣分 |
| `test_handles_insufficient_kline_rows` | 数据不足保守处理 |

作业测试：

| 测试 | 场景 |
| --- | --- |
| `test_job_reads_codes_and_writes_csv` | 指定代码批量分析 |
| `test_job_uses_cache` | 缓存复用 |
| `test_job_refreshes_cache` | 强制刷新 |
| `test_job_continues_when_single_code_fails` | 单票失败不影响整批 |

## 10. 验收标准

V1 完成后应满足：

1. 输入一只股票最近 120 日 K 线，可以输出个股周期和 K 线分。
2. 平台突破、启动、主升、加速、高位衰竭、下跌反抽能被区分。
3. 每个分项都有可解释理由。
4. 能批量分析候选股 shortlist。
5. 能被 `IntradayCandidates` 复用并参与最终封板概率计算。
