# ThemeSelection 题材板块选择方案

`ThemeSelection` 是打板流程的第二个模块。它接在 `MarketCycle` 后面，不直接决定买哪只股票，而是判断今天资金主要围绕哪些题材展开，以及哪些题材允许进入候选股模块。

第一版目标不是做复杂 NLP 或全自动题材理解，而是先把涨停池、昨日反馈、市场宽度和题材标签放进一个可复盘、可解释、可迭代的评分框架。

## 1. 模块目标

题材模块回答三个问题：

1. 今天资金主攻方向是什么。
2. 这个方向是否有前排、梯队、容量和持续性。
3. 在当前市场周期下，这个方向是否值得进入候选股筛选。

它不负责：

- 选择最终买入股票。
- 判断集合竞价是否超预期。
- 执行买入、卖出和仓位控制。

这些由后续 `IntradayCandidates`、`AuctionDecision`、`BuyExecution`、`SellDecision` 和 `RiskControl` 模块处理。

## 2. 策略边界

第一版沿用主线情绪打板模型的边界：

- 市场范围：A 股沪深主板 10cm。
- 默认排除 ST、PT、退市相关股票。
- 默认排除创业板、科创板、北交所。
- 重点研究主线题材里的首板、1 进 2、核心换手板。
- 暂不覆盖高位妖股重仓接力。

题材模块可以保留全市场统计字段用于观察，但输出给候选股模块的白名单应优先约束在主板 10cm 样本里。

## 3. 输入数据

### 3.1 直接复用 MarketCycle 输出

优先读取：

```text
outputs/market_cycle_YYYYMMDD/result.json
```

核心字段：

| 字段 | 用途 |
| --- | --- |
| `next_context.trade_date` | 交易日期 |
| `next_context.market_regime` | 当前周期：`主升`、`修复`、`混沌`、`退潮`、`冰点` |
| `next_context.market_score` | 市场周期总分 |
| `next_context.attack_level` | 攻击强度 |
| `next_context.allow_trade` | 是否允许继续进入题材模块 |
| `next_context.max_position_pct` | 当前周期下单票仓位上限 |
| `next_context.risk_flags` | 周期风险标记 |
| `next_context.data_quality` | 上游数据质量 |

使用原则：

- 如果 `allow_trade=false`，题材模块只生成观察报告，不输出可交易白名单。
- 如果 `market_regime=主升`，可以更重视扩散和容量。
- 如果 `market_regime=修复`，优先选择前排强、封板质量高、昨日反馈好的题材。
- 如果 `market_regime=混沌`，只允许少数高确定性题材进入观察。
- 如果风险标记包含 `晋级率偏低`、`炸板率偏高`、`昨日涨停负溢价`，题材入选阈值上调。

### 3.2 当前已有 CSV 数据包

| 文件 | 在题材模块中的用途 |
| --- | --- |
| `limit_up_pool.csv` | 当日涨停股、行业聚合、连板梯队、封板时间、封单金额、炸板次数、成交额、市值、换手率 |
| `previous_limit_feedback.csv` | 昨日涨停股今日反馈、同题材晋级率、平均溢价、高位负反馈 |
| `market_breadth_snapshot.csv` | 题材内非涨停股票扩散、上涨下跌分布、成交额和市值补充 |
| `limit_down_detected_from_snapshot.csv` | 题材风险过滤，识别题材内跌停或盘中触及跌停风险 |
| `failed_limit_up_pool.csv` | 题材内炸板压力和分歧程度 |

第一版可以先用 `limit_up_pool.csv` 的 `industry` 做基础聚合，再逐步接入更准确的题材标签。

### 3.3 第一版需要补充的数据

#### 同花顺热点题材归因

用途：

- 获取强势股人工运营的 `reason` 标签。
- 把行业聚合升级成真实题材聚合。
- 识别跨行业主线，例如 AI 硬件、机器人、芯片国产替代、低空经济等。

字段重点：

| 字段 | 用途 |
| --- | --- |
| `code` | 与涨停池按股票代码匹配 |
| `name` | 人工核对 |
| `reason` | 题材归因标签，第一版按 `+` 拆分 |
| `zhangfu` | 强势股涨幅 |
| `huanshou` | 换手率 |
| `chengjiaoe` | 成交额 |
| `ddejingliang` | 大单净量 |

#### 东财个股所属概念/板块

用途：

- 给涨停股补充概念标签和 BK 板块代码。
- 解决个股同时属于多个题材的问题。
- 辅助同花顺 `reason` 缺失时的题材归类。

注意：

- 东财返回的板块混合行业、概念、地域。
- 第一版可以直接使用板块名，不强行精细分类。
- 批量请求要限速，避免触发东财风控。

## 4. 题材候选生成

第一版按三层候选生成：

### 4.1 行业候选

来源：`limit_up_pool.csv.industry`

优点：

- 现有数据已经具备。
- 聚合简单，能快速跑通完整流程。

缺点：

- 行业不等于题材。
- 一个真实题材可能横跨多个行业。
- 行业名无法解释政策、事件、产品链等催化。

用途：

- 第一版基础 fallback。
- 人工复盘时观察涨停集中度。

### 4.2 题材标签候选

来源：同花顺热点 `reason`

处理方式：

```text
reason = "算力租赁+AI政务+数据中心"
tags = ["算力租赁", "AI政务", "数据中心"]
```

同一只股票可以属于多个标签。题材聚合时，一只股票可以贡献给多个候选题材，但最终输出中应保留 `source_tags` 和 `member_stocks`，方便人工复核。

### 4.3 概念板块候选

来源：东财个股所属概念/板块

使用方式：

- 将每只涨停股映射到多个板块名。
- 与同花顺 `reason` 标签合并。
- 过滤地域、宽泛指数、过泛行业标签。

第一版可以先保留所有标签，再通过人工维护一个简单的排除词表，例如：

```text
HS300、融资融券、深股通、沪股通、预亏预减、贵州板块
```

## 5. 评分框架

题材总分 100 分，由 6 个分项构成。

| 分项 | 权重 | 含义 |
| --- | ---: | --- |
| 热度扩散 `heat` | 25 | 涨停数量、强势股数量、题材内上涨扩散 |
| 前排梯队 `leadership` | 20 | 最早封板、连板高度、梯队完整度 |
| 封板质量 `limit_quality` | 15 | 封单金额、炸板次数、回封情况、换手质量 |
| 持续反馈 `continuity` | 20 | 昨日同题材晋级率、平均溢价、高标反馈 |
| 容量流动性 `capacity` | 10 | 成交额、流通市值、是否有容量中军 |
| 题材一致性 `consensus` | 10 | 题材标签、概念归属、行业聚合是否互相印证 |

### 5.1 热度扩散 heat

核心指标：

- `limit_up_count`：题材内涨停家数。
- `first_board_count`：题材内首板数量。
- `strong_stock_count`：同花顺热点中归属该题材的强势股数量。
- `advancers_count`：题材内上涨股票数量。
- `breadth_ratio`：题材内上涨占比。

建议评分：

| 条件 | 分数 |
| --- | ---: |
| 涨停数 `>= 8` 且有明显扩散 | 25 |
| 涨停数 `5 - 7` | 20 |
| 涨停数 `3 - 4` | 15 |
| 涨停数 `2` | 8 |
| 涨停数 `1` | 3 |

说明：

- 单一独苗不适合作为主线题材，但可保留为观察题材。
- 如果涨停数量多但上涨扩散差，应降分。

### 5.2 前排梯队 leadership

核心指标：

- `earliest_first_limit_time`：题材内最早首次封板时间。
- `max_consecutive_boards`：题材内最高连板数。
- `board_distribution`：首板、2 板、3 板及以上分布。
- `front_row_count`：10:00 前封板数量。

建议评分：

| 条件 | 分数 |
| --- | ---: |
| 有 3 板及以上，且 10:00 前有多个前排 | 20 |
| 有 2 板，且首板补涨充足 | 16 |
| 只有首板，但前排集中且封板早 | 12 |
| 多数为下午板或后排板 | 6 |
| 无清晰前排 | 2 |

说明：

- 前排代表资金态度，梯队代表持续性。
- 在 `晋级率偏低` 的周期里，必须更重视前排和梯队，不能只看涨停数量。

### 5.3 封板质量 limit_quality

核心指标：

- `seal_amount_yuan`：封板资金。
- `seal_amount_to_float_mcap`：封单金额 / 流通市值。
- `failed_open_count`：开板次数。
- `first_limit_time` 与 `last_limit_time`：是否一封到底，还是反复开板。
- `turnover_pct`：换手率。
- `amount_yuan`：成交额。

建议评分：

| 条件 | 分数 |
| --- | ---: |
| 多数前排封板早、开板少、封单充足 | 15 |
| 有分歧但能回封，封单和成交额匹配 | 12 |
| 炸板次数偏多但最终回封 | 8 |
| 多数烂板、尾盘板、封单弱 | 4 |
| 题材内炸板压力明显 | 1 |

说明：

- 封单金额需要结合流通市值看，不能只看绝对值。
- 极低换手的一字板可能强，但也可能买不到；候选股模块再进一步处理。

### 5.4 持续反馈 continuity

核心指标：

- `theme_promotion_rate_pct`：昨日同题材涨停今日晋级率。
- `theme_avg_next_day_premium_pct`：昨日同题材涨停今日平均涨跌幅。
- `theme_high_board_negative_count`：昨日同题材高位股今日大跌数量。
- `promoted_leader_count`：昨日题材核心股今日晋级数量。

建议评分：

| 条件 | 分数 |
| --- | ---: |
| 晋级率 `>= 40%` 且平均溢价 `>= 3%` | 20 |
| 晋级率 `25% - 39.99%` 或平均溢价为正 | 15 |
| 晋级率偏低但平均溢价未明显转负 | 10 |
| 平均溢价为负，或核心股不及预期 | 5 |
| 高位股明显负反馈 | 1 |

说明：

- 打板策略非常重视次日反馈。
- 如果昨日同题材没有样本，第一版给中性分，但标记 `continuity_sample_missing`。

### 5.5 容量流动性 capacity

核心指标：

- `theme_amount_yuan`：题材内涨停股成交额合计。
- `median_amount_yuan`：题材内成交额中位数。
- `median_float_market_cap_yuan`：题材内流通市值中位数。
- `capacity_anchor_count`：是否存在容量中军或大成交核心。

建议评分：

| 条件 | 分数 |
| --- | ---: |
| 有容量中军，成交额充足，题材能容纳资金 | 10 |
| 成交额中等，可支持普通短线参与 | 8 |
| 多数为小票，容量一般 | 5 |
| 成交额过小，流动性差 | 2 |

说明：

- 题材容量越大，越容易成为主线。
- 但打板候选股未必一定选容量票，容量主要用于题材级别判断。

### 5.6 题材一致性 consensus

核心指标：

- 同花顺 `reason` 标签是否集中。
- 东财概念板块是否与 `reason` 一致。
- 涨停股行业是否能互相解释。
- 是否存在明确新闻、政策、产业催化。

建议评分：

| 条件 | 分数 |
| --- | ---: |
| 标签、概念、行业互相印证，主线清晰 | 10 |
| 标签较集中，但仍有部分噪音 | 8 |
| 主要靠行业聚合，题材解释一般 | 5 |
| 股票之间关联弱，像随机涨停集合 | 2 |

说明：

- 第一版不强依赖新闻和研报。
- 如果后续接入新闻催化，可以把它并入本项或单独拆成 `catalyst`。

## 6. 风险标记

题材模块需要输出 `risk_flags`。第一版建议包括：

| 风险标记 | 触发条件 |
| --- | --- |
| `题材独苗` | 题材内涨停数只有 1 |
| `后排为主` | 多数涨停在 10:30 后或下午封板 |
| `炸板偏多` | 题材内平均开板次数偏高，或炸板池中同题材数量较多 |
| `封单偏弱` | 封单金额相对流通市值偏低 |
| `持续性不足` | 昨日同题材晋级率低或平均溢价差 |
| `高位负反馈` | 昨日同题材高位股今日明显大跌 |
| `容量不足` | 题材内成交额和流通市值过小 |
| `题材不纯` | 标签分散、行业分散、概念难以互相解释 |
| `数据不足` | 缺少同花顺热点、概念归属或昨日反馈样本 |

风险标记不一定直接阻断题材，但会影响最终状态。

## 7. 周期约束

题材模块必须受 `MarketCycle` 约束。

| 周期 | 题材模块策略 |
| --- | --- |
| `主升` | 可选主线和强分支，容许一定扩散追踪 |
| `修复` | 只选前排明确、封板质量好、反馈不差的题材 |
| `混沌` | 只输出观察题材，除非题材得分极高且风险很少 |
| `退潮` | 不输出交易白名单，只输出观察报告 |
| `冰点` | 不输出交易白名单，只记录潜在新方向 |

建议阈值：

| 周期 | `pass` 阈值 | `watch` 阈值 |
| --- | ---: | ---: |
| `主升` | `>= 70` | `55 - 69.99` |
| `修复` | `>= 75` | `60 - 74.99` |
| `混沌` | `>= 82` | `65 - 81.99` |
| `退潮` | 不允许 `pass` | `>= 70` 可观察 |
| `冰点` | 不允许 `pass` | `>= 75` 可观察 |

如果上游 `risk_flags` 包含严重亏钱效应，例如 `昨日涨停负溢价`、`高位股负反馈`、`炸板率偏高`，则 `pass` 阈值再提高 5 分。

## 8. 输出结构

第一版输出文件建议：

```text
outputs/theme_selection_YYYYMMDD/
  theme_candidates.csv
  theme_selection_decision_trace.csv
  result.json
  manifest.json
```

### 8.1 result.json

建议结构：

```json
{
  "module": "theme_selection",
  "trade_date": "2026-06-30",
  "status": "pass",
  "score": 78.5,
  "summary": "题材主线集中在半导体与光学光电方向，半导体容量最大但晋级率一般，光学光电前排更强。",
  "signals": {
    "market_context": {
      "market_regime": "修复",
      "attack_level": "标准出手",
      "market_score": 75
    },
    "theme_count": 12,
    "selected_theme_count": 2
  },
  "risk_flags": ["晋级率偏低"],
  "selected_themes": [
    {
      "theme_name": "半导体",
      "score": 78.5,
      "status": "pass",
      "rank": 1,
      "member_stock_count": 15,
      "limit_up_count": 15,
      "max_consecutive_boards": 2,
      "earliest_first_limit_time": "094029",
      "risk_flags": ["晋级率一般"],
      "source_tags": ["半导体", "芯片", "国产替代"]
    }
  ],
  "next_context": {
    "trade_date": "2026-06-30",
    "allowed_themes": ["半导体", "光学光电"],
    "watch_themes": ["通用设备"],
    "blocked_themes": [],
    "market_regime": "修复",
    "attack_level": "标准出手",
    "max_position_pct": 0.15,
    "preferred_next_modules": ["intraday_candidates"]
  }
}
```

### 8.2 theme_candidates.csv

建议字段：

| 字段 | 说明 |
| --- | --- |
| `trade_date` | 交易日期 |
| `rank` | 题材排名 |
| `theme_name` | 题材名称 |
| `status` | `pass` / `watch` / `block` |
| `score` | 总分 |
| `heat_score` | 热度扩散分 |
| `leadership_score` | 前排梯队分 |
| `limit_quality_score` | 封板质量分 |
| `continuity_score` | 持续反馈分 |
| `capacity_score` | 容量流动性分 |
| `consensus_score` | 题材一致性分 |
| `limit_up_count` | 题材内涨停数量 |
| `first_board_count` | 首板数量 |
| `second_board_count` | 2 板数量 |
| `high_board_count` | 3 板及以上数量 |
| `max_consecutive_boards` | 最高连板 |
| `earliest_first_limit_time` | 最早封板时间 |
| `front_row_count` | 10:00 前封板数量 |
| `total_seal_amount_yuan` | 题材内封单金额合计 |
| `total_amount_yuan` | 题材内成交额合计 |
| `median_float_market_cap_yuan` | 流通市值中位数 |
| `theme_promotion_rate_pct` | 昨日同题材晋级率 |
| `theme_avg_next_day_premium_pct` | 昨日同题材平均溢价 |
| `risk_flags` | 题材风险标记 |
| `source_tags` | 题材来源标签 |
| `member_codes` | 成员股票代码 |
| `member_names` | 成员股票名称 |

### 8.3 theme_selection_decision_trace.csv

用于记录每个题材每个分项为什么得分，便于复盘和调参。

建议字段：

| 字段 | 说明 |
| --- | --- |
| `trade_date` | 交易日期 |
| `theme_name` | 题材名称 |
| `indicator` | 分项名称 |
| `raw_value` | 原始值 |
| `score` | 分项得分 |
| `max_score` | 分项满分 |
| `reason` | 打分解释 |
| `data_source` | 数据来源 |

## 9. 状态判定

题材状态分三类：

| 状态 | 含义 |
| --- | --- |
| `pass` | 可以进入候选股模块 |
| `watch` | 只观察，除非次日竞价明显超预期 |
| `block` | 不参与，不进入候选股模块 |

判定顺序：

1. 如果 `MarketCycle.allow_trade=false`，所有题材最高只能是 `watch`。
2. 计算题材总分。
3. 根据市场周期选择不同阈值。
4. 根据题材自身风险标记降级。
5. 输出 `allowed_themes` 和 `watch_themes`。

降级规则建议：

- `题材独苗`：最高 `watch`。
- `高位负反馈`：从 `pass` 降为 `watch`。
- `炸板偏多` 且周期不是 `主升`：从 `pass` 降为 `watch`。
- `题材不纯` 且得分低于 80：最高 `watch`。
- `数据不足`：保留评分，但置信度降低。

## 10. 第一版实现顺序

建议按以下顺序实现：

1. 定义 `ThemeSelectionInput`、`ThemeCandidate`、`ThemeSelectionResult`。
2. 读取 `MarketCycle.result.json`，建立周期约束。
3. 读取 `limit_up_pool.csv`，按 `industry` 生成行业候选。
4. 用行业候选跑通 6 项评分和 `result.json` 输出。
5. 生成 `theme_candidates.csv` 和 `theme_selection_decision_trace.csv`。
6. 接入同花顺热点 `reason`，将候选从行业升级到题材标签。
7. 接入东财概念归属，补充多标签映射。
8. 接入 `previous_limit_feedback.csv`，计算同题材持续反馈。
9. 接入 `failed_limit_up_pool.csv` 和跌停检测，完善风险标记。
10. 增加单元测试和样例数据回放。

## 11. 第一版可接受的简化

为了尽快跑通闭环，第一版允许：

- 先用 `industry` 代替真实题材。
- 同一只股票可以同时归属多个题材。
- 缺少同花顺热点或概念归属时，输出 `数据不足` 风险标记，不中断流程。
- 缺少昨日反馈样本时，`continuity` 给中性分，但降低置信度。
- 不做复杂语义合并，例如暂不自动把 `AI算力`、`数据中心`、`液冷服务器` 合成一个大题材。

## 12. 后续优化方向

后续可以逐步加入：

- 题材别名和父子层级，例如 `AI算力` 下挂 `液冷服务器`、`CPO`、`光模块`。
- 新闻和公告催化强度。
- 研报覆盖和产业趋势验证。
- 题材轮动历史，例如近 3 日、5 日、10 日持续性。
- 题材内核心股地位识别：龙头、容量中军、先锋、补涨、后排。
- 题材拥挤度和退潮信号。
- 盘中实时题材强度变化。

第一版的关键是让题材选择有结构、有留痕、有上下游契约。后面所有复杂能力都应该围绕这个骨架迭代。
