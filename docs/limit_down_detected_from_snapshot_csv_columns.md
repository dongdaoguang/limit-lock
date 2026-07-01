# limit_down_detected_from_snapshot.csv 字段说明

本文档说明 `outputs/market_cycle_20260630/limit_down_detected_from_snapshot.csv` 每一列的含义和使用方式。

对应数据包：

- 数据包名称：`limit_down_detected_from_snapshot`
- 数据来源：全市场实时快照，当前主要来自腾讯实时行情兜底
- CSV 文件：`outputs/market_cycle_20260630/limit_down_detected_from_snapshot.csv`

## 1. 重要说明

`limit_down_pool.csv` 来自东方财富跌停专题池，更偏“跌停池/封跌停池”口径。

`limit_down_detected_from_snapshot.csv` 是从全市场快照按个股真实跌停价反算出来的结果，用于识别：

- 收在跌停价的股票。
- 盘中触及跌停价但未必封死的股票。
- 未进入东方财富跌停专题池，但价格层面已经到达跌停价的股票。

周期判断中的 `limit_down_count` 会使用东方财富跌停池，以及本文件中 `is_closed_at_limit_down=True` 的记录，按股票代码合并去重后的数量。

`is_touched_limit_down=True` 但 `is_closed_at_limit_down=False` 的记录只作为盘中风险审计线索保留，不计入周期评分里的跌停家数。

## 2. 检测规则

按股票代码和名称推断涨跌幅制度：

| 股票类型 | 跌停幅度 |
| --- | --- |
| 沪深主板普通股 | 10% |
| 创业板、科创板普通股 | 20% |
| ST / PT / 退市相关股票 | 5% |

计算：

```text
calculated_limit_down_price = round(previous_close * (1 - limit_down_pct / 100), 2)
```

如果 `low <= calculated_limit_down_price + 0.01`，则认为盘中触及跌停价。

如果 `latest_price <= calculated_limit_down_price + 0.01`，则认为当前/收盘在跌停价。

如果快照里的最新价、最低价或昨收价为空或小于等于 0，则跳过该记录，避免用异常行情值误判跌停。

## 3. 字段总览

| 字段 | 说明 |
| --- | --- |
| `trade_date` | 交易日期 |
| `sequence` | 本地生成的顺序号 |
| `code` | 股票代码 |
| `name` | 股票名称 |
| `market_segment` | 市场分段，如 `main_board_sh`、`chinext` |
| `latest_price` | 最新价 |
| `change_pct` | 当前涨跌幅，百分比 |
| `low` | 当日最低价 |
| `previous_close` | 前收盘价 |
| `calculated_limit_down_price` | 按涨跌幅制度计算出的跌停价 |
| `limit_down_pct` | 使用的跌停幅度，如 10、20、5 |
| `is_closed_at_limit_down` | 是否当前/收盘价在跌停价 |
| `is_touched_limit_down` | 是否盘中触及跌停价 |
| `amount_yuan` | 成交额，元 |
| `turnover_pct` | 换手率，百分比 |
| `float_market_cap_yuan` | 流通市值，元 |
| `total_market_cap_yuan` | 总市值，元 |
| `is_main_board_10cm` | 是否属于主板 10cm 非 ST 样本 |
| `is_st_or_delisting` | 是否为 ST/PT/退市相关名称 |
| `detection_note` | 检测状态，`closed_at_limit_down` 或 `touched_limit_down_intraday` |
| `source` | 数据来源标识 |

## 4. 使用方式

人工复核跌停风险时：

1. 先看 `limit_down_pool.csv`，确认东方财富专题池口径。
2. 再看 `limit_down_detected_from_snapshot.csv`，确认是否有价格层面到达跌停价但未进入专题池的股票。
3. 重点关注 `is_main_board_10cm=True` 且 `is_closed_at_limit_down=True` 的记录。

例如法狮龙 `605318` 属于主板 10cm，若 `latest_price` 等于 `calculated_limit_down_price`，即使未进入东方财富跌停池，也应纳入周期风险里的跌停压力。
