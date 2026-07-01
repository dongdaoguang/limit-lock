# market_cycle_decision_trace.csv 字段说明

本文档说明 `outputs/market_cycle_20260630/market_cycle_decision_trace.csv` 每一列的含义和使用方式。

对应数据包：

- 数据包名称：`market_cycle_decision_trace`
- 数据来源：`MarketCycleAnalyzer` 的最终评分结果
- CSV 文件：`outputs/market_cycle_20260630/market_cycle_decision_trace.csv`
- 样本日期：`2026-06-30`

## 1. 重要说明

`market_cycle_decision_trace.csv` 不是新的行情输入数据，而是周期判断的决策留痕。

它把 `result.json` 里的关键判断过程展开成表格，便于人工复核：

- 每个组件指标代表什么。
- 指标输入值是多少。
- 使用什么打分规则。
- 实际得了多少分。
- 总分是多少。
- 最后为什么判断为当前周期。
- 对应的交易策略是什么。

## 2. 字段总览

| 字段 | 说明 |
| --- | --- |
| `trade_date` | 当前交易日期 |
| `sequence` | 决策行顺序 |
| `row_type` | 行类型，`component` 为组件评分，`summary` 为汇总结论 |
| `indicator` | 指标英文标识 |
| `indicator_name` | 指标中文名称 |
| `meaning` | 指标含义 |
| `input_value` | 指标输入值 |
| `score` | 本项得分 |
| `max_score` | 本项满分 |
| `scoring_rule` | 打分规则 |
| `decision_reason` | 本次判断原因 |
| `result_value` | 本行输出结果 |

## 3. 行类型

组件评分行包括：

- `limit_up_heat`：涨停热度，满分 20。
- `risk_pressure`：风险压力，满分 20。
- `height`：连板高度，满分 15。
- `premium`：次日溢价，满分 15。
- `breadth`：市场宽度，满分 10。
- `turnover`：成交额变化，满分 10。
- `index`：指数环境，满分 10。

汇总结论行包括：

- `risk_flags`：风险标记。
- `total_score`：总分。
- `regime`：周期判断。
- `trade_policy`：交易策略。

## 4. 使用方式

如果 `result.json` 给出的周期是 `修复`，可以打开这个 CSV 查看：

1. 哪些指标贡献了主要分数。
2. 哪些指标拖累了总分。
3. 是否触发风险标记。
4. 为什么最终不是 `主升` 或 `混沌`。

这张表适合作为交易前复盘和策略调参的审计记录。
