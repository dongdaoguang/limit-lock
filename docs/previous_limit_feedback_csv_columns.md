# previous_limit_feedback.csv 字段说明

本文档说明 `outputs/market_cycle_20260630/previous_limit_feedback.csv` 每一列的含义、单位、来源字段和使用注意事项。

对应数据包：

- 数据包名称：`previous_limit_feedback`
- 数据来源：东方财富昨日涨停池、东方财富今日涨停池、东方财富今日全市场快照
- CSV 文件：`outputs/market_cycle_20260630/previous_limit_feedback.csv`
- 样本日期：`2026-06-30`

## 1. 重要说明

`previous_limit_feedback.csv` 用来回答一个问题：昨日涨停股今天反馈如何。

它不是估算表，而是由三个真实接口拼接得到：

- 昨日涨停池：确定“昨日涨停股名单”和昨日连板高度。
- 今日涨停池：判断昨日涨停股今天是否继续涨停，即是否晋级。
- 今日全市场快照：读取今日实时价格、涨跌幅、成交额、换手率等反馈。

当前 CSV 保留昨日涨停池的完整范围，没有在写入 CSV 时过滤主板、创业板、科创板、ST、退市股。市场周期模块在计算主板 10cm 情绪时会再做过滤。

## 2. 字段总览

| 字段 | 说明 |
| --- | --- |
| `trade_date` | 当前交易日期 |
| `previous_trade_date` | 上一交易日期 |
| `sequence` | 昨日涨停池原始顺序 |
| `code` | 股票代码 |
| `market` | 东方财富市场代码，通常 `0` 为深市，`1` 为沪市 |
| `name` | 昨日涨停池中的股票名称 |
| `previous_consecutive_boards` | 昨日收盘时的连板数 |
| `previous_first_limit_time` | 昨日首次封板时间，`HHMMSS` |
| `previous_last_limit_time` | 昨日最后封板时间，`HHMMSS` |
| `previous_seal_amount_yuan` | 昨日封板资金，元 |
| `previous_failed_open_count` | 昨日炸板次数 |
| `previous_industry` | 东方财富行业 |
| `current_name` | 今日快照中的股票名称 |
| `current_price` | 今日最新价，元 |
| `current_change_pct` | 今日涨跌幅，百分比 |
| `current_change_amount` | 今日涨跌额，元 |
| `current_open` | 今日开盘价，元 |
| `current_high` | 今日最高价，元 |
| `current_low` | 今日最低价，元 |
| `current_previous_close` | 今日快照中的昨收价，元 |
| `current_amount_yuan` | 今日成交额，元 |
| `current_turnover_pct` | 今日换手率，百分比 |
| `current_float_market_cap_yuan` | 今日流通市值，元 |
| `current_total_market_cap_yuan` | 今日总市值，元 |
| `is_promoted` | 今日是否继续涨停 |
| `is_high_board` | 昨日是否为 3 板及以上 |
| `is_high_board_negative` | 昨日 3 板及以上个股今日是否跌幅不小于 5% |
| `feedback_status` | 反馈状态 |
| `source` | 数据来源标识 |

## 3. feedback_status 规则

| 值 | 含义 |
| --- | --- |
| `promoted` | 昨日涨停股今日继续涨停 |
| `high_board_negative` | 昨日 3 板及以上个股今日跌幅不小于 5% |
| `positive` | 今日涨幅大于 0，但未继续涨停 |
| `negative` | 今日跌幅小于 0，且不属于高标大面 |
| `flat` | 今日涨跌幅等于 0 |
| `unknown` | 今日快照存在，但涨跌幅字段缺失 |
| `no_snapshot` | 今日全市场快照未匹配到该股票 |

## 4. 在周期判断中的用途

这个数据包会支持三个关键输入项：

- `avg_next_day_premium_pct`：昨日涨停股今日平均涨跌幅。
- `promotion_rate_pct`：昨日涨停股今日继续涨停比例。
- `high_board_negative_count`：昨日 3 板及以上个股今日跌幅不小于 5% 的数量。

如果 `previous_limit_feedback.csv` 为空，说明上一交易日无法推断或昨日涨停池接口未返回数据，相关评分项应保持中性或标记为数据不足，不能用快照估算替代真实昨日涨停反馈。
