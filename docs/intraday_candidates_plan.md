# IntradayCandidates 候选股与封板概率设计方案

`IntradayCandidates` 是打板流程的第三个模块。它接在 `MarketCycle` 和 `ThemeSelection` 后面，负责从主线题材里筛出次日值得观察的股票，并给出每只股票明天触及涨停、收盘封板、晋级成功的概率估计。

第一版目标不是做黑箱预测，而是建立一套可复盘、可解释、可回测、可逐步校准的候选股框架。这个模块应该回答四个问题：

1. 哪些股票值得进入明天的竞价观察池。
2. 每只股票在题材里的地位是什么。
3. 每只股票当前处于个股短线周期的哪个阶段。
4. 在当前市场周期、题材强度和个股状态下，明天封板概率大概是多少。

它不直接负责：

- 次日集合竞价是否买入。
- 盘口排板、撤单、扫板、回封确认。
- 持仓卖出。
- 仓位和账户级风控。

这些由后续 `AuctionDecision`、`BuyExecution`、`SellDecision` 和 `RiskControl` 模块处理。

## 1. 模块位置

完整流程：

```text
MarketCycle
  -> ThemeSelection
  -> IntradayCandidates
  -> AuctionDecision
  -> BuyExecution
  -> SellDecision
  -> RiskControl
  -> TradeJournal
```

`MarketCycle` 解决“今天能不能打板、用多大攻击强度”。

`ThemeSelection` 解决“今天主线题材是什么、哪些题材允许进入个股筛选”。

`IntradayCandidates` 解决“这些题材里，哪些股票值得明天重点盯”。

`AuctionDecision` 再解决“明天开盘是否超预期、是否真的出手”。

## 2. 策略边界

第一版沿用现有系统边界：

- 市场范围：A 股沪深主板 10cm。
- 默认排除 ST、PT、退市风险股。
- 默认排除创业板、科创板、北交所。
- 重点覆盖首板、1 进 2、2 进 3、主线核心换手板。
- 暂不把高位妖股重仓接力作为主策略。
- 候选股模块只产生观察池，不产生最终买入指令。

这个边界非常重要。打板模型最怕一开始试图覆盖所有形态：首板、连板、反包、趋势中军、20cm、ST、可转债全部混在一起，会导致评分标准互相污染。第一版只把主线情绪打板这件事打穿。

## 3. 输入数据

### 3.1 上游模块输出

候选股模块优先读取：

```text
outputs/market_cycle_YYYYMMDD/result.json
outputs/theme_selection_YYYYMMDD/result.json
```

从 `MarketCycle.next_context` 使用：

| 字段 | 用途 |
| --- | --- |
| `trade_date` | 当前交易日 |
| `market_regime` | 市场周期：`主升`、`修复`、`混沌`、`退潮`、`冰点` |
| `market_score` | 市场周期评分 |
| `attack_level` | 攻击强度 |
| `allow_trade` | 是否允许继续筛选候选股 |
| `max_position_pct` | 下游仓位上限参考 |
| `risk_flags` | 市场风险，如 `晋级率偏低`、`炸板率偏高` |
| `data_quality` | 上游数据质量 |

从 `ThemeSelection.next_context` 使用：

| 字段 | 用途 |
| --- | --- |
| `allowed_themes` | 允许进入候选股模块的题材 |
| `watch_themes` | 只观察、不主动交易的题材 |
| `blocked_themes` | 不进入候选的题材 |
| `allow_trade` | 题材层是否允许进入个股筛选 |
| `market_regime` | 透传市场周期 |
| `attack_level` | 透传攻击强度 |
| `max_position_pct` | 透传仓位上限 |

从 `ThemeSelection.signals.themes` 使用：

| 字段 | 用途 |
| --- | --- |
| `theme_name` | 个股归属题材 |
| `rank` | 题材排序 |
| `status` | `pass` / `watch` / `block` |
| `score` | 题材总分 |
| `component_scores` | 热度、梯队、封板质量、持续性、容量、一致性 |
| `metrics` | 题材内涨停数、连板高度、晋级率、溢价、炸板等 |
| `risk_flags` | 题材风险 |
| `member_codes` | 题材涨停成员 |

### 3.2 现有 CSV 数据

第一版不要求新增外部数据，先复用 `MarketCycle` 已经生成的数据包：

| 文件 | 用途 |
| --- | --- |
| `limit_up_pool.csv` | 今日涨停股基础池，含封板时间、封单、换手、成交额、市值、连板高度 |
| `failed_limit_up_pool.csv` | 今日炸板股，辅助判断题材分歧和个股弱转强观察 |
| `previous_limit_feedback.csv` | 昨日涨停今日反馈，计算个股和题材的晋级、溢价、负反馈 |
| `limit_down_pool.csv` | 跌停风险，识别同题材负反馈 |
| `limit_down_detected_from_snapshot.csv` | 全市场快照反算跌停/触及跌停风险 |
| `market_breadth_snapshot.csv` | 全市场股票快照，可用于后续补充题材扩散和未涨停中军 |

### 3.3 核心必需数据：个股 K 线分析

个股 K 线分析不是 V2 增强项，而是 `IntradayCandidates` 的核心输入。候选股模块必须先用市场周期、题材和涨停数据初筛一批股票，再对这些股票做个股 K 线周期分析，最后合成最终分数和封板概率。

推荐拆成独立模块：

```text
StockKlineAnalysis
  -> 输出个股自身周期、K线形态、量价结构、历史股性和风险
IntradayCandidates
  -> 读取 StockKlineAnalysis 结果，合成最终候选分和封板概率
```

这样做有三个好处：

- 个股自身周期判断不会被题材评分淹没。
- 后续 `AuctionDecision`、`SellDecision`、`RiskControl`、复盘回测都可以复用同一套个股 K 线评分。
- K 线数据拉取成本较高，可以只对初筛后的股票批量计算，避免全市场低效扫描。

K 线数据优先级：

| 优先级 | 数据 | 来源 | 用途 |
| ---: | --- | --- | --- |
| 1 | 历史日 K | mootdx | 开高低收、成交量、成交额，计算趋势和周期 |
| 2 | 历史日 K 带均线 | 百度股市通 | mootdx 不可用时兜底，直接获得 MA5/10/20 |
| 3 | 实时行情和涨跌停价 | 腾讯财经 | 校验今日涨停价、市值、换手、量比 |
| 4 | 涨停/炸板历史 | 本地每日输出累积 | 计算历史股性、涨停记忆、炸板率、晋级率 |
| 5 | 日级资金流 | 东财 push2his | 可选增强，验证量价启动是否有资金持续性 |
| 6 | 龙虎榜 | 东财 datacenter | 可选增强，判断席位和高辨识度资金 |
| 7 | 解禁/减持/公告 | 东财 / 巨潮 | 可选风险扣分 |

数据源原则：

- 日 K 优先走 mootdx；mootdx 不可用时，使用百度股市通 K 线兜底。
- 腾讯财经只补实时价、涨跌停价、市值、换手、量比等行情字段。
- 东财仅用于它独有的数据，并串行限流。
- 候选股模块不直接全市场拉 K 线，只对初筛后的候选股票拉取。

同花顺热点 reason、东财概念归属、资金流、龙虎榜、公告新闻仍然有价值，但它们不是替代 K 线周期判断的因子，而是 K 线分析之外的题材和风险增强因子。

## 4. 输出数据

候选股模块运行后创建：

```text
outputs/intraday_candidates_YYYYMMDD/
```

目录包含：

- `input.json`：归一化后的候选股输入。
- `result.json`：模块标准输出，供 `AuctionDecision` 读取。
- `candidates.csv`：候选股票明细。
- `intraday_candidates_decision_trace.csv`：每只股票评分和入池理由留痕。
- `stock_kline_analysis.csv`：初筛股票的 K 线周期分析结果。
- `manifest.json`：文件清单。
- `run_intraday_candidates.log`：运行日志。

### 4.1 result.json

继续沿用 `ModuleResult`：

```json
{
  "module": "intraday_candidates",
  "trade_date": "2026-06-30",
  "status": "pass",
  "score": 82,
  "summary": "生成次日观察池12只，其中核心候选4只，最高封板概率48%。",
  "signals": {
    "market_context": {},
    "theme_context": {},
    "candidate_count": 12,
    "core_candidate_count": 4,
    "kline_analyzed_count": 12,
    "top_candidate": {},
    "top_kline_candidate": {},
    "candidates": []
  },
  "risk_flags": [],
  "next_context": {
    "trade_date": "2026-06-30",
    "allow_trade": true,
    "candidate_count": 12,
    "core_candidate_count": 4,
    "candidate_codes": [],
    "core_candidate_codes": [],
    "kline_analyzed_codes": [],
    "max_position_pct": 0.15,
    "market_regime": "修复",
    "attack_level": "标准出手",
    "preferred_next_modules": ["auction_decision"]
  }
}
```

`status` 判定：

| 状态 | 含义 |
| --- | --- |
| `pass` | 有核心候选，允许进入竞价决策 |
| `watch` | 有观察候选，但没有达到主动交易质量 |
| `block` | 没有候选，或上游周期/题材阻断 |

### 4.2 candidates.csv

建议字段：

| 字段 | 含义 |
| --- | --- |
| `trade_date` | 交易日 |
| `candidate_rank` | 候选股排名 |
| `candidate_status` | `core` / `watch` / `blocked` |
| `code` | 股票代码 |
| `name` | 股票名称 |
| `theme_name` | 归属题材 |
| `theme_rank` | 题材排名 |
| `theme_status` | 题材状态 |
| `theme_score` | 题材分 |
| `preliminary_score` | 初筛分：市场、题材、地位、封板质量 |
| `kline_score` | 个股 K 线周期分 |
| `candidate_score` | 最终候选总分 |
| `touch_limit_probability` | 明日触及涨停概率 |
| `close_limit_probability` | 明日收盘封板概率 |
| `promotion_probability` | 明日晋级成功概率，首板等价于 1 进 2 |
| `stock_role` | 个股地位 |
| `stock_stage` | 个股短线阶段，来自 K 线分析模块 |
| `kline_cycle_phase` | K 线周期阶段 |
| `trend_structure` | 趋势结构 |
| `volume_price_state` | 量价状态 |
| `price_position_state` | 价格位置状态 |
| `consecutive_boards` | 当前连板数 |
| `first_limit_time` | 首次封板时间 |
| `last_limit_time` | 最后封板时间 |
| `failed_open_count` | 今日开板次数 |
| `seal_amount_yuan` | 封单金额 |
| `seal_amount_to_float_mcap` | 封单 / 流通市值 |
| `turnover_pct` | 换手率 |
| `amount_yuan` | 成交额 |
| `float_market_cap_yuan` | 流通市值 |
| `relative_theme_position` | 题材内相对位置 |
| `market_context_score` | 周期环境分 |
| `theme_context_score` | 题材环境分 |
| `stock_position_score` | 个股地位分 |
| `limit_quality_score` | 封板质量分 |
| `kline_cycle_score` | K 线周期分项 |
| `trend_structure_score` | 趋势结构分项 |
| `volume_price_score` | 量价结构分项 |
| `limit_memory_score` | 涨停记忆/股性分项 |
| `kline_risk_penalty` | K 线风险扣分 |
| `risk_penalty` | 风险扣分 |
| `risk_flags` | 个股风险 |
| `score_reasons` | 评分理由 |
| `auction_watch_conditions` | 次日竞价观察条件 |

### 4.3 决策留痕 CSV

`intraday_candidates_decision_trace.csv` 用于复盘和调参。

建议字段：

| 字段 | 含义 |
| --- | --- |
| `trade_date` | 交易日 |
| `candidate_rank` | 候选排名 |
| `code` | 股票代码 |
| `name` | 股票名称 |
| `row_type` | `component` / `risk` / `decision` / `probability` |
| `indicator` | 指标英文名 |
| `indicator_name` | 指标中文名 |
| `meaning` | 指标含义 |
| `input_value` | 输入值 |
| `score` | 本项得分 |
| `max_score` | 本项满分 |
| `scoring_rule` | 评分规则 |
| `decision_reason` | 判断理由 |
| `result_value` | 结果值 |

这份留痕比总分本身更重要。打板策略的迭代依赖复盘，复盘必须能看到“当时为什么选它”。

## 5. 候选池生成

候选池分三层生成。

### 5.1 核心候选池

来源：`limit_up_pool.csv` 中属于 `allowed_themes` 的主板 10cm 涨停股。

用途：

- 主线题材前排。
- 首板 1 进 2 候选。
- 2 进 3 或更高晋级候选。
- 核心换手板。

默认只有 `ThemeSelection.status=pass` 的题材可以产生核心候选。

### 5.2 观察候选池

来源：

- `limit_up_pool.csv` 中属于 `watch_themes` 的股票。
- `failed_limit_up_pool.csv` 中属于 `allowed_themes` 且收盘强度仍高的股票。
- 题材内明显容量中军，但未涨停的股票。该部分 V2 再启用。

用途：

- 次日弱转强观察。
- 题材临界状态观察。
- 主线中军对题材持续性的辅助判断。

观察候选默认不输出为可交易核心候选，但可以进入 `AuctionDecision` 的题材验证上下文。

### 5.3 阻断池

被硬过滤或风险过高的股票进入阻断池，仅用于复盘。

阻断原因包括：

- 非主板 10cm。
- ST、PT、退市。
- 所属题材为 `block`。
- 尾盘后排烂板。
- 封单极弱。
- 开板次数过多。
- 市值或成交额不符合策略边界。
- 市场/题材上游已阻断。

## 6. 硬过滤规则

硬过滤先于评分。不能让低质量股票靠某几个高分项混进候选池。

### 6.1 市场与题材过滤

| 条件 | 处理 |
| --- | --- |
| `MarketCycle.allow_trade=false` | 不生成核心候选，只生成观察报告 |
| `ThemeSelection.allow_trade=false` | 不生成核心候选，只生成观察报告 |
| 市场周期为 `退潮` 或 `冰点` | 默认无核心候选，除非后续人工开关允许 |
| 题材状态为 `block` | 个股不进入候选 |
| 题材风险含 `高位负反馈` | 题材内个股降级或阻断 |
| 题材风险含 `题材独苗` | 只允许前排观察，不给高概率 |

### 6.2 股票范围过滤

沿用现有 `is_main_board_10cm` 逻辑：

```text
000 / 001 / 002 / 003 / 600 / 601 / 603 / 605
```

排除：

- 代码为空或非 6 位。
- 名称包含 `ST`、`PT`、`退`。
- 创业板 `300/301`。
- 科创板 `688/689`。
- 北交所 `8/4/9` 中非沪主板样本。

### 6.3 流动性过滤

建议第一版阈值：

| 指标 | 默认阈值 | 说明 |
| --- | ---: | --- |
| `amount_yuan` | `>= 1亿` | 太小容易无法成交或被控盘 |
| `float_market_cap_yuan` | `>= 20亿` | 太小波动失真，除非题材龙头 |
| `float_market_cap_yuan` | `<= 300亿` | 太大 1 进 2 弹性不足，容量中军可例外 |
| `turnover_pct` | `>= 1%` | 极低换手多为一字板，标记不可买 |
| `turnover_pct` | `<= 45%` | 极端换手代表筹码分歧过大 |

这些阈值不是永久规则，应放入可配置参数。

### 6.4 封板质量过滤

| 条件 | 处理 |
| --- | --- |
| `first_limit_time >= 14:30:00` | 默认阻断或降级为观察 |
| `failed_open_count >= 5` | 默认阻断 |
| `seal_amount_to_float_mcap < 0.001` | 默认阻断 |
| `failed_open_count >= 3` 且非题材核心 | 阻断 |
| 今日炸板后未封住 | 只进入弱转强观察，不作为核心候选 |

## 7. 个股地位标签

每只股票必须打 `stock_role`，因为不同地位的同一分数含义不同。

| 标签 | 含义 | 主要判断依据 |
| --- | --- | --- |
| `theme_leader` | 题材龙头 | 题材内最高板、最早板、辨识度最高 |
| `height_leader` | 市场或题材高度板 | 连板高度处于题材第一或全市场高位 |
| `front_runner` | 前排先锋 | 封板早，带动题材，但高度未必最高 |
| `promotion_candidate` | 晋级候选 | 首板或二板质量较好，适合观察次日晋级 |
| `capacity_core` | 容量中军 | 成交额大、市值大，对题材强度有代表性 |
| `replacement` | 补涨 | 题材强，个股位置靠后但有补涨逻辑 |
| `back_row` | 后排 | 封板晚、地位低、题材内排序靠后 |
| `risk_repair` | 分歧修复 | 炸板、回封、弱转强观察，不直接高看 |
| `inaccessible_board` | 买不到的一字/秒板 | 强度高但交易可达性差 |

### 7.1 题材内排序特征

对同一题材内股票计算相对位置：

- `theme_board_rank`：按连板高度、首次封板时间排序。
- `theme_time_rank`：按首次封板时间排序。
- `theme_seal_rank`：按封单 / 流通市值排序。
- `theme_amount_rank`：按成交额排序。
- `theme_failed_open_rank`：按开板次数排序。

示例规则：

```text
if consecutive_boards == theme_max_boards and first_limit_time <= theme_earliest_time + 10min:
    stock_role = "theme_leader"
elif first_limit_time <= 10:00 and theme_time_rank <= 3:
    stock_role = "front_runner"
elif amount_yuan >= 10亿 and float_market_cap_yuan >= 80亿:
    stock_role = "capacity_core"
elif consecutive_boards <= 1 and first_limit_time >= 10:30:
    stock_role = "back_row"
```

## 8. 个股 K 线分析模块

`StockKlineAnalysis` 应该作为独立打分模块存在，并且是候选股最终分数的核心组成部分。它回答的问题不是“这只股票今天涨停质量如何”，而是：

1. 这只股票自身处于启动、主升、加速、分歧、衰竭还是反抽周期。
2. 当前 K 线结构是否支持明天继续封板。
3. 今日涨停是在平台突破、趋势延续、高位加速，还是高位诱多。
4. 量价关系是健康放量、缩量一致、爆量分歧，还是量能衰竭。
5. 历史股性是否支持次日晋级。

### 8.1 模块职责

`StockKlineAnalysis` 输入个股历史 K 线和当日涨停数据，输出：

- `kline_score`：0-100 分。
- `cycle_phase`：个股自身周期阶段。
- `trend_structure`：趋势结构。
- `volume_price_state`：量价结构。
- `price_position_state`：价格位置。
- `limit_memory_state`：涨停记忆和历史股性。
- `risk_flags`：K 线风险。
- `score_reasons`：每个分项的解释。

它应该能被多个模块复用：

```text
IntradayCandidates      -> 用它合成最终候选分和封板概率
AuctionDecision         -> 用它判断竞价强弱是否匹配个股周期
SellDecision            -> 用它判断持仓是否进入衰竭/破位
RiskControl             -> 用它识别高位衰竭和大面风险
TradeJournal / Backtest -> 用它复盘不同个股周期的胜率
```

### 8.2 核心 K 线指标

第一版至少需要最近 120 个交易日的日 K。

| 指标 | 含义 |
| --- | --- |
| `return_3d_pct` | 3 日涨幅，识别短线加速 |
| `return_5d_pct` | 5 日涨幅 |
| `return_10d_pct` | 10 日涨幅 |
| `return_20d_pct` | 20 日涨幅 |
| `return_60d_pct` | 60 日涨幅 |
| `drawdown_from_60d_high_pct` | 距 60 日高点回撤 |
| `price_position_120d_pct` | 当前价在 120 日区间分位 |
| `breakout_60d_high` | 是否突破 60 日新高 |
| `ma5 / ma10 / ma20 / ma60` | 均线结构 |
| `ma_alignment` | 均线多头、空头、缠绕 |
| `close_above_ma5_days` | 连续站上 MA5 天数 |
| `amount_ratio_5d` | 今日成交额 / 5 日均成交额 |
| `amount_ratio_20d` | 今日成交额 / 20 日均成交额 |
| `turnover_ratio_20d` | 今日换手 / 20 日均换手 |
| `volatility_20d` | 20 日波动率 |
| `limit_up_count_20d` | 20 日涨停次数 |
| `limit_up_count_60d` | 60 日涨停次数 |
| `failed_limit_count_20d` | 20 日炸板次数 |
| `next_day_premium_after_limit_avg` | 历史涨停次日平均溢价 |
| `promotion_rate_after_first_board` | 历史首板后晋级率 |

### 8.3 个股周期阶段

| 阶段 | 含义 | 典型 K 线特征 | 交易含义 |
| --- | --- | --- | --- |
| `base_breakout` | 底部或平台突破 | 长时间横盘后放量突破平台或 60 日新高 | 首板和 1 进 2 价值高 |
| `launch_confirm` | 启动确认 | 近 20 日首次涨停，均线转多，量能放大但未爆量 | 最适合进入候选 |
| `main_rising` | 主升阶段 | MA5/10/20 多头，价格沿 MA5/10 上行，量价配合 | 可参与核心晋级 |
| `healthy_divergence` | 健康分歧 | 上升途中放量换手，未破关键均线，回封质量好 | 次日看弱转强 |
| `acceleration` | 加速一致 | 连板或连续大涨，缩量或秒板，短期涨幅较大 | 强但买点苛刻 |
| `high_extension` | 高位延伸 | 20/60 日涨幅高，价格处于 120 日高分位 | 降低概率，防一致转分歧 |
| `exhaustion` | 高位衰竭 | 爆量、长上影、反复炸板、封单弱、远离均线 | 原则上不做 |
| `rebound_only` | 超跌反抽 | 均线空头，低位涨停但趋势未扭转 | 只观察，不给高分 |
| `downtrend_noise` | 下跌中噪音 | MA20/60 向下，涨停未改变下跌结构 | 阻断或低分 |
| `unknown` | 数据不足 | K 线不足或数据异常 | 保守处理 |

注意：`stock_stage` 必须优先来自 K 线周期，而不是只由当日封板时间推断。当日涨停行为只能作为阶段修正。

### 8.4 K 线评分框架

`StockKlineAnalysis` 输出 100 分：

| 分项 | 权重 | 含义 |
| --- | ---: | --- |
| `cycle_phase` | 25 | 个股自身周期是否处于适合接力的位置 |
| `trend_structure` | 20 | 均线、趋势、突破结构 |
| `volume_price` | 20 | 成交额、换手、放量/缩量是否健康 |
| `price_position` | 15 | 当前价位是否过高、是否刚突破平台 |
| `limit_memory` | 15 | 历史涨停活跃度、晋级率、次日溢价 |
| `kline_risk_penalty` | -20 到 0 | 高位衰竭、趋势破坏、爆量诱多等风险 |

建议分数解释：

```text
kline_score =
  cycle_phase
  + trend_structure
  + volume_price
  + price_position
  + limit_memory
  + kline_risk_penalty
```

### 8.5 阶段分 cycle_phase，25 分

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

### 8.6 趋势结构分 trend_structure，20 分

| 条件 | 分数 |
| --- | ---: |
| MA5 > MA10 > MA20，且 MA20 走平向上 | 20 |
| 突破 60 日新高，且收盘站上 MA5/10/20 | 18 |
| 均线开始多头发散，但 MA20 仍未明显上行 | 15 |
| 均线缠绕后放量突破 | 14 |
| 只站上短期均线，MA20/60 仍压制 | 9 |
| 均线空头排列中的单日涨停 | 4 |
| 涨停后仍低于 MA20 | 2 |

### 8.7 量价结构分 volume_price，20 分

| 条件 | 分数 |
| --- | ---: |
| 放量突破，成交额为 20 日均值 1.5-3 倍 | 20 |
| 连板中温和缩量，封板稳定 | 17 |
| 健康换手，成交额放大但未失控 | 16 |
| 缩量一字或秒板，强但可达性差 | 12 |
| 放量过大，成交额超过 20 日均值 5 倍 | 8 |
| 高位爆量且反复开板 | 3 |
| 量能不足，涨停缺少确认 | 2 |

### 8.8 价格位置分 price_position，15 分

| 条件 | 分数 |
| --- | ---: |
| 刚突破中期平台，处于 120 日 50%-80% 分位 | 15 |
| 突破 60 日新高但短期涨幅可控 | 13 |
| 处于主升中段，距离 MA10/20 不远 | 11 |
| 120 日高分位但未明显衰竭 | 8 |
| 20 日涨幅过大且远离 MA5/10 | 4 |
| 高位滞涨或长上影后再封板 | 2 |

### 8.9 涨停记忆分 limit_memory，15 分

| 条件 | 分数 |
| --- | ---: |
| 60 日内有活跃涨停记忆，历史次日溢价好，炸板率低 | 15 |
| 20 日内首次启动，历史没有明显负反馈 | 12 |
| 有涨停活跃度，但次日溢价一般 | 9 |
| 历史经常炸板或冲高回落 | 5 |
| 历史涨停后大面频繁 | 1 |

### 8.10 K 线风险扣分

| 风险 | 扣分 |
| --- | ---: |
| `高位衰竭`：短期涨幅大、爆量、封单弱 | -10 |
| `趋势未扭转`：均线空头中的单日涨停 | -8 |
| `远离均线`：价格远离 MA5/10，容易分歧 | -6 |
| `爆量诱多`：成交额极端放大但封板质量差 | -8 |
| `历史股性差`：涨停后次日负反馈多 | -6 |
| `涨停过密`：短期连续加速且未充分换手 | -5 |
| `数据不足` | -3 |

## 9. 两阶段评分框架

候选股模块采用两阶段评分：

```text
Stage 1: 初筛评分
  市场周期 + 题材强度 + 个股地位 + 当日封板质量
  -> preliminary_score
  -> 选出需要做 K 线分析的 shortlist

Stage 2: K 线评分
  调用 StockKlineAnalysis
  -> kline_score / stock_stage / kline_risk_flags

Final:
  candidate_score = preliminary_score * 55% + kline_score * 45%
  -> touch_limit_probability / close_limit_probability / promotion_probability
```

`kline_score` 权重为 45%，因为个股自身周期是判断明天能否继续封板的核心变量。市场和题材决定“风向”，K 线决定“这只船现在还能不能顺风跑”。

### 9.1 初筛分 preliminary_score

初筛分 100 分，只用于决定哪些股票进入 K 线分析，以及给最终分数提供策略上下文。

| 因子组 | 权重 | 含义 |
| --- | ---: | --- |
| `market_context` | 20 | 市场周期、攻击强度、市场风险 |
| `theme_context` | 30 | 题材排名、强度、持续性、风险 |
| `stock_position` | 25 | 个股地位、题材内相对位置 |
| `limit_quality` | 25 | 封板时间、开板次数、封单、换手 |
| `preliminary_risk_penalty` | -20 到 0 | 当日封板和题材风险扣分 |

进入 K 线分析的规则：

| 条件 | 处理 |
| --- | --- |
| `preliminary_score >= 60` | 进入 K 线分析 |
| 题材排名第 1 且个股为前排 | 即使 55-59 分也进入 |
| `stock_role=theme_leader` | 必须进入 |
| `stock_role=back_row` 且分数 < 70 | 不拉 K 线，直接观察或阻断 |
| 上游市场或题材阻断 | 不拉 K 线，只输出观察报告 |

### 9.2 市场环境分 market_context，20 分

| 条件 | 分数 |
| --- | ---: |
| `market_regime=主升` 且 `attack_level=积极出手` | 20 |
| `market_regime=主升` 或 `attack_level=标准出手` | 17 |
| `market_regime=修复` 且允许交易 | 15 |
| `market_regime=混沌` 且允许交易 | 10 |
| `market_regime=退潮` | 4 |
| `market_regime=冰点` | 2 |
| `allow_trade=false` | 0 |

风险调整：

- `晋级率偏低`：减 2。
- `炸板率偏高`：减 3。
- `昨日涨停负溢价`：减 4。
- `高位股负反馈`：减 5。

最低不低于 0。

### 9.3 题材环境分 theme_context，30 分

| 条件 | 分数 |
| --- | ---: |
| 题材排名第 1，状态 `pass`，分数 >= 80 | 30 |
| 题材排名前 3，状态 `pass` | 26 |
| 题材状态 `pass` | 22 |
| 题材状态 `watch`，分数 >= 70 | 14 |
| 题材状态 `watch`，分数 < 70 | 8 |
| 题材状态 `block` | 0 |

风险调整：

- `题材独苗`：减 4。
- `后排为主`：减 2。
- `炸板偏多`：减 3。
- `持续性不足`：减 3。
- `高位负反馈`：减 6。
- `题材不纯`：减 1。

### 9.4 个股地位分 stock_position，25 分

| 地位 | 分数 |
| --- | ---: |
| `theme_leader` | 25 |
| `height_leader` | 23 |
| `front_runner` | 20 |
| `capacity_core` | 17 |
| `promotion_candidate` | 16 |
| `replacement` | 10 |
| `risk_repair` | 8 |
| `back_row` | 4 |
| `inaccessible_board` | 10 |

说明：

- `inaccessible_board` 强度很高，但交易可达性差，因此不给满分。
- `capacity_core` 不一定适合打板，但对题材持续性有意义。
- `back_row` 即使涨停，也不应给高概率。

### 9.5 封板质量分 limit_quality，25 分

| 条件 | 分数 |
| --- | ---: |
| 09:35 前封板、无开板、封单 / 流通市值 >= 1% | 25 |
| 10:00 前封板、开板 <= 1、封单 / 流通市值 >= 0.5% | 21 |
| 10:30 前封板、开板 <= 2、最终封住 | 16 |
| 有分歧回封、开板 <= 3 | 12 |
| 尾盘封板或开板偏多 | 6 |
| 封单极弱或反复开板 | 1 |

换手修正：

- 换手过低且非龙头：减 2，标记 `买入可达性差`。
- 换手过高且非核心：减 3，标记 `筹码分歧过大`。
- 成交额明显不足：减 2。

### 9.6 初筛风险扣分 preliminary_risk_penalty

| 风险 | 扣分 |
| --- | ---: |
| 市场高位负反馈 | -8 |
| 题材高位负反馈 | -8 |
| 后排尾盘板 | -6 |
| 开板次数 >= 4 | -6 |
| 封单 / 流通市值 < 0.2% | -5 |
| 所属题材炸板偏多 | -4 |
| 流通市值过小或成交额过小 | -4 |
| 换手极端过高 | -4 |
| 一字板买不到 | -3 |
| 当日涨停不可达，缩量一字且封单过强 | -3 |
| 未来 30 日大比例解禁，可选增强 | -5 |
| 近期公告或减持风险，可选增强 | -5 |

扣分下限为 -20。

### 9.7 最终分合成

初筛完成后，对 shortlist 调用 `StockKlineAnalysis`：

```text
candidate_score = round(preliminary_score * 0.55 + kline_score * 0.45, 2)
```

强制降级规则：

| K 线结果 | 处理 |
| --- | --- |
| `cycle_phase=exhaustion` | 最高只能 `watch` |
| `cycle_phase=downtrend_noise` | 最高只能 `watch`，多数情况下阻断 |
| `kline_score < 45` | 不进入核心候选 |
| `kline_score < 35` | 阻断 |
| `kline_risk_flags` 包含 `高位衰竭` | 最高只能 `watch` |
| `kline_risk_flags` 包含 `趋势未扭转` | 最高只能 `watch` |
| `cycle_phase=base_breakout` 且题材为 `pass` | 可上调为核心候选 |
| `cycle_phase=launch_confirm` 且封板质量好 | 优先进入核心候选 |

这意味着：题材再强，如果个股 K 线已经高位衰竭，也不能给高封板概率；个股 K 线处于漂亮的启动突破，如果题材和周期支持，则应明显提高候选优先级。

## 10. 概率设计

候选股模块必须输出概率，但不能伪装成绝对精确。第一版概率来自 `candidate_score` 的规则映射，`candidate_score` 已经合成了初筛分和 K 线周期分；后续再用历史样本校准。

建议输出三个概率：

| 概率 | 定义 |
| --- | --- |
| `touch_limit_probability` | 明天盘中触及涨停价的概率 |
| `close_limit_probability` | 明天收盘仍封住涨停的概率 |
| `promotion_probability` | 明天晋级成功概率，首板为 1 进 2，二板为 2 进 3 |

### 10.1 为什么不直接把分数当概率

打板样本存在严重条件偏差：

- 只有涨停股才进入样本。
- 市场周期决定基础成功率。
- 题材主线与后排差异巨大。
- 一字板强但不可买。
- 高位板胜率和赔率不是线性关系。

因此 `candidate_score=80` 不代表 80% 封板概率。分数只是排序和解释，概率需要校准。这里的关键是：概率必须基于最终分，而不是只基于题材分或涨停质量分。

### 10.2 V1 概率映射

先用最终分给基础映射：

| 分数 | `touch_limit_probability` | `close_limit_probability` |
| ---: | ---: | ---: |
| >= 88 | 60% - 75% | 45% - 60% |
| 80 - 87 | 45% - 60% | 32% - 45% |
| 72 - 79 | 32% - 45% | 22% - 32% |
| 65 - 71 | 22% - 32% | 15% - 22% |
| 55 - 64 | 12% - 22% | 8% - 15% |
| < 55 | < 12% | < 8% |

再按市场周期修正：

| 市场周期 | 修正 |
| --- | ---: |
| `主升` | `close_limit_probability + 5%` |
| `修复` | 不修正 |
| `混沌` | `-5%` |
| `退潮` | `-12%` |
| `冰点` | `-15%` |

按个股地位修正：

| 地位 | 修正 |
| --- | ---: |
| `theme_leader` | `+5%` |
| `front_runner` | `+3%` |
| `promotion_candidate` | `+2%` |
| `capacity_core` | `-2%`，但提高题材验证权重 |
| `replacement` | `-4%` |
| `back_row` | `-8%` |
| `risk_repair` | `-5%`，等待竞价确认 |

按 K 线周期修正：

| K 线周期 | 修正 |
| --- | ---: |
| `base_breakout` | `+5%` |
| `launch_confirm` | `+5%` |
| `main_rising` | `+3%` |
| `healthy_divergence` | `+1%`，但交给竞价确认 |
| `acceleration` | `-2%`，强但可达性差 |
| `high_extension` | `-6%` |
| `rebound_only` | `-8%` |
| `downtrend_noise` | `-12%` |
| `exhaustion` | `-18%` |

按 K 线评分修正：

| 条件 | 修正 |
| --- | ---: |
| `kline_score >= 85` | `+4%` |
| `kline_score >= 75` | `+2%` |
| `kline_score < 55` | `-6%` |
| `kline_score < 45` | `-12%` |

硬约束：

- `cycle_phase=exhaustion` 时，`close_limit_probability` 最高不超过 18%。
- `cycle_phase=downtrend_noise` 时，`close_limit_probability` 最高不超过 15%。
- `kline_score < 45` 时，`close_limit_probability` 最高不超过 20%。
- `cycle_phase=base_breakout` 或 `launch_confirm` 且题材 `pass` 时，允许进入较高概率区间。

最终概率需要截断：

```text
close_limit_probability = min(max(value, 1%), 65%)
touch_limit_probability = min(max(value, 3%), 80%)
```

第一版不要给出 80% 以上的收盘封板概率。A 股打板的真实不确定性很高，高概率会给人错误安全感。

### 10.3 V2 校准

当积累足够历史样本后：

1. 以每个交易日收盘后的 `candidates.csv` 为样本。
2. 次日收盘后打标签：
   - 是否触及涨停。
   - 是否收盘封住涨停。
   - 是否晋级成功。
   - 次日开盘涨幅、最高涨幅、收盘涨幅。
   - 是否出现大面。
3. 用历史样本训练逻辑回归或 LightGBM。
4. 用 isotonic calibration 或 Platt scaling 做概率校准。
5. 按市场周期、题材类型、连板高度分桶检查校准曲线。

评价指标：

| 指标 | 用途 |
| --- | --- |
| AUC | 排序能力 |
| Brier Score | 概率校准质量 |
| Calibration Curve | 分桶概率是否真实 |
| Top-N Hit Rate | 每日前 N 候选命中率 |
| Average Next-Day Premium | 次日平均溢价 |
| Max Drawdown After Entry | 风险 |
| Failed Board Rate | 炸板率 |

## 11. 次日观察条件

候选股模块不直接买入，但必须给 `AuctionDecision` 输出观察条件。

### 11.1 通用观察条件

每只候选股输出 `auction_watch_conditions`：

```text
1. 竞价涨幅不能明显低于同题材核心股。
2. 竞价金额需要达到昨日成交额的一定比例。
3. 9:20 后不能出现明显撤单衰减。
4. 同题材前排不能集体低开或核按钮。
5. 市场周期不能从修复转退潮。
6. 若为分歧回封股，必须弱转强。
7. 若为一字加速股，不追缩量一致后的首次大分歧。
```

### 11.2 按角色输出条件

`theme_leader`：

- 竞价应高开或强平开。
- 同题材后排不能严重负反馈。
- 如果昨日为缩量加速，次日需要关注是否开板补量。

`front_runner`：

- 竞价强度应排名题材前列。
- 不能被同题材更高辨识度股票明显卡位。

`promotion_candidate`：

- 首板次日竞价需要强于题材平均。
- 竞价金额不能太弱。
- 若同题材龙头低于预期，该股自动降级。

`risk_repair`：

- 只看弱转强。
- 低开、平开无量、9:20 后撤单明显则放弃。

`back_row`：

- 默认不交易。
- 仅用于观察题材扩散。

## 12. 风险标签

每只候选股输出 `risk_flags`，建议包括：

| 风险标签 | 触发条件 |
| --- | --- |
| `后排股` | 题材内封板时间靠后、地位低 |
| `尾盘板` | 首封时间 >= 14:30 |
| `炸板偏多` | 开板次数 >= 3 |
| `封单偏弱` | 封单 / 流通市值过低 |
| `买入可达性差` | 一字或秒板，换手过低 |
| `筹码分歧过大` | 换手极高、成交额异常放大 |
| `题材不纯` | 仅行业归类，无题材标签印证 |
| `题材负反馈` | 同题材跌停、炸板或高位负反馈 |
| `K线数据不足` | 无法计算个股周期 |
| `历史股性差` | 涨停后溢价差或炸板率高，来自 K 线分析 |
| `高位衰竭` | 高位爆量、反复开板、尾盘回封 |
| `趋势未扭转` | 下跌趋势中的单日涨停 |
| `远离均线` | 价格短期远离 MA5/10 |
| `爆量诱多` | 高位成交额极端放大但封板质量差 |
| `一字加速` | 强但不可买，后续分歧风险高 |

风险标签不只是给用户看，也会传给 `AuctionDecision`。

## 13. 候选状态判定

个股输出三个状态：

| 状态 | 条件 |
| --- | --- |
| `core` | 分数高、题材允许、风险可控，进入次日核心观察 |
| `watch` | 有观察价值，但不满足主动交易条件 |
| `blocked` | 风险过高或不符合策略边界 |

建议阈值：

| 市场周期 | core 阈值 | watch 阈值 |
| --- | ---: | ---: |
| `主升` | 72 | 58 |
| `修复` | 76 | 62 |
| `混沌` | 82 | 68 |
| `退潮` | 101 | 72 |
| `冰点` | 101 | 75 |

降级规则：

- 有 `高位衰竭`：最高只能 `watch`。
- 有 `趋势未扭转`：最高只能 `watch`。
- `kline_score < 45`：最高只能 `watch`。
- `kline_score < 35`：`blocked`。
- 有 `后排股` 且非 `主升`：最高只能 `watch`。
- 有 `尾盘板`：最高只能 `watch`。
- 有 `题材负反馈`：最高只能 `watch`。
- 有 `炸板偏多` 且非 `theme_leader`：最高只能 `watch`。
- 所属题材为 `watch`：最高只能 `watch`。
- 所属题材为 `block`：`blocked`。

## 14. 数据结构设计

### 14.1 输入类

建议新增：

```python
@dataclass(frozen=True)
class IntradayCandidatesInput:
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
    metadata: dict[str, Any] = field(default_factory=dict)
```

`kline_analysis_by_code` 来自 `StockKlineAnalysis`。候选股 job 可以先初筛 shortlist，再调用 K 线分析器补齐该字段。

### 14.2 输出类

```python
@dataclass(frozen=True)
class IntradayCandidatesResult(ModuleResult):
    core_candidates: list[dict[str, Any]] = field(default_factory=list)
    watch_candidates: list[dict[str, Any]] = field(default_factory=list)
    blocked_candidates: list[dict[str, Any]] = field(default_factory=list)
```

### 14.3 候选股对象

单只股票建议字段：

```python
{
    "trade_date": "2026-06-30",
    "rank": 1,
    "status": "core",
    "code": "002407",
    "name": "多氟多",
    "theme_name": "化学制品",
    "theme_rank": 3,
    "theme_score": 73,
    "preliminary_score": 78,
    "kline_score": 86,
    "score": 81.6,
    "probabilities": {
        "touch_limit": 0.52,
        "close_limit": 0.38,
        "promotion": 0.34
    },
    "stock_role": "front_runner",
    "stock_stage": "launch_confirm",
    "kline_analysis": {
        "cycle_phase": "launch_confirm",
        "trend_structure": "ma_bullish_breakout",
        "volume_price_state": "healthy_volume_breakout",
        "price_position_state": "platform_breakout",
        "limit_memory_state": "active_without_bad_memory"
    },
    "component_scores": {},
    "metrics": {},
    "risk_flags": [],
    "score_reasons": {},
    "auction_watch_conditions": []
}
```

## 15. 实现拆分

建议新增文件：

```text
src/limit_lock/intraday_candidates.py
src/limit_lock/intraday_candidates_job.py
src/limit_lock/stock_kline_analysis.py
src/limit_lock/stock_kline_analysis_job.py
scripts/run_intraday_candidates.py
scripts/run_stock_kline_analysis.py
tests/test_intraday_candidates.py
tests/test_intraday_candidates_job.py
tests/test_stock_kline_analysis.py
tests/test_stock_kline_analysis_job.py
docs/intraday_candidates_plan.md
docs/stock_kline_analysis_plan.md
```

### 15.1 纯计算模块

`stock_kline_analysis.py` 负责：

- 输入个股历史 K 线。
- 计算趋势、均线、涨幅、价格位置、量价结构、涨停记忆。
- 输出 `kline_score`、`cycle_phase`、分项分数、风险标签和解释。
- 不读取上游题材，也不判断是否买入。

`intraday_candidates.py` 负责：

- 输入数据结构。
- 主分析器 `IntradayCandidatesAnalyzer`。
- 候选池生成。
- 硬过滤。
- 题材上下文映射。
- 个股地位识别。
- 初筛评分。
- 调用或读取 `StockKlineAnalysis` 结果。
- 合成最终评分。
- 概率映射。
- 风险标签。
- 结果状态。

它不负责：

- 文件读写。
- 外部接口请求。
- 日志。

### 15.2 作业模块

`stock_kline_analysis_job.py` 负责：

- 对指定股票列表拉取或读取历史日 K。
- 优先使用本地缓存，避免重复请求。
- 输出 `stock_kline_analysis.csv` 和可复用 JSON。

`intraday_candidates_job.py` 负责：

- 读取 `MarketCycle` 和 `ThemeSelection` 输出。
- 读取现有 CSV 数据包。
- 先运行初筛，生成 shortlist。
- 对 shortlist 调用 `StockKlineAnalysis`。
- 调用 analyzer。
- 写出 `input.json`、`result.json`、`candidates.csv`、`stock_kline_analysis.csv`、`decision_trace.csv`、`manifest.json`。
- 写日志。

第一版允许新增 K 线拉取，因为这是核心因子；但只对初筛 shortlist 拉取，并做本地缓存。

### 15.3 脚本入口

```bash
PYTHONPATH=src python3 scripts/run_intraday_candidates.py --date 2026-06-30
```

单独运行 K 线分析：

```bash
PYTHONPATH=src python3 scripts/run_stock_kline_analysis.py --date 2026-06-30 --codes 002407,603290
```

可选参数：

```text
--output-root outputs
--log-level INFO
--include-watch-themes
--max-candidates 20
--min-core-score 76
--kline-lookback-days 120
--refresh-kline-cache
```

## 16. 第一版开发路线

### 阶段 1：实现 StockKlineAnalysis 纯计算模块

目标：

- 定义 `StockKlineAnalysisInput` 和 `StockKlineAnalysisResult`。
- 输入最近 120 日 K 线，输出 `kline_score`、`cycle_phase`、趋势结构、量价结构、价格位置、涨停记忆和风险标签。
- 实现 `base_breakout`、`launch_confirm`、`main_rising`、`healthy_divergence`、`acceleration`、`high_extension`、`exhaustion`、`rebound_only`、`downtrend_noise`、`unknown` 的阶段识别。

验收：

- 平台突破、主升、加速、高位衰竭、下跌反抽能被样例数据区分。
- 每个 K 线分项都有分数和解释。

### 阶段 2：K 线数据作业化

目标：

- 增加 `stock_kline_analysis_job.py` 和 `scripts/run_stock_kline_analysis.py`。
- 支持对指定股票列表拉取最近 120 日 K 线。
- 建立本地 K 线缓存，避免重复请求。
- 输出 `stock_kline_analysis.csv`。

验收：

- 能对一批股票生成稳定 K 线评分。
- K 线接口失败时错误清晰，且不影响已有缓存复用。

### 阶段 3：跑通候选初筛

目标：

- 从 `theme_selection_YYYYMMDD/result.json` 读取题材白名单。
- 从 `market_cycle_YYYYMMDD/limit_up_pool.csv` 读取涨停池。
- 只保留主板 10cm、白名单题材内股票。
- 计算 `preliminary_score`。
- 生成需要 K 线分析的 shortlist。

验收：

- 当 `ThemeSelection` 有 `selected_themes` 时，能生成候选。
- 当 `ThemeSelection` 阻断时，结果为 `watch` 或 `block`。

### 阶段 4：合成 K 线评分和最终概率

目标：

- 实现 `stock_role`。
- 接入 `StockKlineAnalysis` 的 `kline_score` 和 `cycle_phase`。
- 合成 `candidate_score = preliminary_score * 55% + kline_score * 45%`。
- 根据最终分和 K 线周期输出三个概率。
- 增加风险标签。

验收：

- 题材内最高板、最早板能标记为前排或龙头。
- 高位衰竭、下跌反抽、平台突破能显著影响最终分。
- 尾盘板、后排、炸板偏多能识别并降级。

### 阶段 5：输出留痕和作业化

目标：

- 实现核心/观察/阻断状态。
- 输出 `candidates.csv`、`stock_kline_analysis.csv` 和 `decision_trace.csv`。
- 增加 job 和脚本。
- 增加单元测试。

验收：

- 每只候选股都有 component scores 和 score reasons。
- 每只候选股都有 K 线周期解释。
- 分数和概率排序符合直觉。
- `decision_trace.csv` 可复盘。

- 测试覆盖硬过滤、角色识别、阶段识别、评分、概率映射、文件输出。
- 能基于 `outputs/market_cycle_20260630` 和 `outputs/theme_selection_20260630` 生成完整结果。

### 阶段 6：历史股性增强

目标：

- 计算近 20/60 日涨停次数、涨幅、位置、炸板、次日溢价。
- 将本地每日涨停池、炸板池、次日反馈累积成个股历史股性表。
- 增强 `limit_memory_score`。

验收：

- 历史活跃股、历史坑票能被区分。
- `limit_memory_score` 能反映真实涨停后表现。

### 阶段 7：概率校准

目标：

- 每日保存候选。
- 次日回填标签。
- 做分桶命中率和校准曲线。
- 调整规则或训练轻量模型。

验收：

- 能看到 20% 桶、30% 桶、40% 桶的真实封板率。
- 概率不是拍脑袋，而是逐步贴近历史事实。

## 17. 测试设计

### 17.1 单元测试

| 测试 | 场景 |
| --- | --- |
| `test_filters_non_main_board` | 排除创业板、科创板、ST |
| `test_blocks_when_market_disallows_trade` | 市场阻断时不出核心候选 |
| `test_uses_allowed_themes_only_for_core` | 只有白名单题材出核心候选 |
| `test_assigns_theme_leader_role` | 题材最高板和最早板识别为龙头 |
| `test_assigns_back_row_role` | 后排尾盘板识别为后排 |
| `test_calls_kline_analysis_for_shortlist` | 初筛后对 shortlist 调用 K 线分析 |
| `test_combines_preliminary_and_kline_score` | 最终分按 55%/45% 合成 |
| `test_blocks_low_kline_score` | K 线分过低时不能进入核心候选 |
| `test_caps_probability_for_exhaustion_phase` | 高位衰竭阶段限制封板概率 |
| `test_scores_market_context_risk_flags` | 市场风险扣分 |
| `test_probability_is_bounded` | 概率上下限 |
| `test_candidate_status_thresholds_by_regime` | 不同周期阈值不同 |

### 17.2 作业测试

| 测试 | 场景 |
| --- | --- |
| `test_job_reads_upstream_outputs` | 正确读取市场和题材输出 |
| `test_job_generates_shortlist_before_kline_fetch` | 先初筛再拉 K 线 |
| `test_job_writes_stock_kline_analysis_csv` | 输出 K 线分析 CSV |
| `test_job_writes_manifest` | 输出 manifest |
| `test_job_writes_candidates_csv` | 输出候选 CSV |
| `test_job_writes_decision_trace` | 输出留痕 CSV |
| `test_job_blocks_without_theme_result` | 缺少上游题材结果时报错清晰 |

## 18. 配置建议

第一版可以先用常量，后续迁移到配置文件。

建议配置项：

```python
DEFAULT_INTRADAY_CANDIDATE_CONFIG = {
    "max_candidates": 20,
    "max_core_candidates": 6,
    "min_amount_yuan": 100_000_000,
    "min_float_market_cap_yuan": 2_000_000_000,
    "max_float_market_cap_yuan": 30_000_000_000,
    "min_seal_to_float_mcap": 0.001,
    "max_failed_open_count_core": 3,
    "late_board_time": "143000",
    "front_row_time": "100000",
    "include_watch_themes": True,
    "kline_score_weight": 0.45,
    "preliminary_score_weight": 0.55,
    "kline_lookback_days": 120,
    "min_preliminary_score_for_kline": 60,
    "min_kline_score_for_core": 45,
}
```

## 19. 关键设计取舍

### 19.1 为什么先规则后模型

选股问题确实适合机器学习，但第一步不应该直接训练模型。

原因：

- 样本标签还没有稳定积累。
- 当前题材归因仍有行业 fallback，标签噪声较大。
- 不同市场周期的样本分布差异极大。
- 打板结果受竞价和盘口影响，收盘后的 K 线和静态数据无法完全决定。
- 黑箱概率很难复盘，很容易误导交易。

所以第一版先建立清晰规则、完整留痕、每日候选样本，并把 K 线周期作为独立可解释模块。等样本够了，再训练和校准模型。

### 19.2 为什么候选股不直接买

收盘后的候选股只能说明“明天值得看”，不能说明“明天可以买”。

最终买入至少还需要：

- 次日市场周期是否延续。
- 竞价是否超预期。
- 同题材前排是否强。
- 是否被卡位。
- 9:20 后撤单是否异常。
- 开盘后是否快速封板或分歧转一致。

因此候选股模块必须和 `AuctionDecision` 分离。

### 19.3 为什么输出概率仍然有意义

即使 V1 概率来自规则映射，它也有价值：

- 可以让候选股排序更直观。
- 可以支持每日 Top-N 复盘。
- 可以积累概率分桶样本。
- 可以暴露过度自信或过度保守的问题。
- 可以逐步演化为校准概率。

关键是文档和输出中要明确：V1 是规则概率，不是统计校准概率。

## 20. V1 验收标准

V1 完成后应满足：

1. 可基于现有 `MarketCycle` 和 `ThemeSelection` 输出独立运行。
2. 先生成 `preliminary_score`，再对 shortlist 执行 K 线分析。
3. 每只核心候选股必须有 `kline_score` 和 `cycle_phase`。
4. 每只候选股有地位标签、阶段标签、评分、概率、风险标签。
5. 每个分数有可解释理由，尤其是 K 线分项理由。
6. 每只候选股有次日竞价观察条件。
7. 上游阻断时不会输出误导性的核心候选。
8. 结果可写入 `result.json`、`candidates.csv`、`stock_kline_analysis.csv`、`decision_trace.csv`。
9. 测试覆盖核心过滤、K 线分析、分数合成、概率和文件输出。

完成 V1 后，策略流程就从“周期判断 + 题材选择”推进到了“个股观察池”。此时虽然还不能自动交易，但已经具备了稳定复盘候选股质量的基础。
