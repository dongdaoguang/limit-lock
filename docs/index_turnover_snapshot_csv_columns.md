# index_turnover_snapshot.csv 字段说明

本文档说明 `outputs/market_cycle_20260630/index_turnover_snapshot.csv` 每一列的含义、单位、来源字段和使用注意事项。

对应数据包：

- 数据包名称：`index_turnover_snapshot`
- 数据来源：腾讯指数实时行情 `tencent_index_quote`
- CSV 文件：`outputs/market_cycle_20260630/index_turnover_snapshot.csv`
- 样本日期：`2026-06-30`

## 1. 重要说明

`index_turnover_snapshot.csv` 用来记录指数层面的成交额快照，当前包含：

- 上证指数：`sh000001`
- 深证成指：`sz399001`

市场周期模块用这两个指数的成交额相加，得到 `market_turnover_yi`，也就是“两市成交额，亿元”。

这是实时或准实时快照，不是历史日 K。盘中运行时代表运行时刻的成交额，盘后运行时更接近全天成交额。

## 2. 字段总览

| 字段 | 说明 |
| --- | --- |
| `trade_date` | 当前交易日期 |
| `sequence` | 快照返回顺序 |
| `index_symbol` | 指数代码，带市场前缀 |
| `index_code` | 指数 6 位代码 |
| `name` | 指数名称 |
| `latest_price` | 指数最新点位 |
| `change_pct` | 指数涨跌幅，百分比 |
| `change_amount` | 指数涨跌点数 |
| `open` | 今日开盘点位 |
| `high` | 今日最高点位 |
| `low` | 今日最低点位 |
| `previous_close` | 昨日收盘点位 |
| `volume` | 成交量，腾讯原始口径 |
| `amount_yuan` | 成交额，元 |
| `amount_yi` | 成交额，亿元 |
| `timestamp` | 腾讯行情时间戳，格式通常为 `YYYYMMDDHHMMSS` |
| `source` | 数据来源标识 |

## 3. 在周期判断中的用途

这个数据包主要支持：

- `market_turnover_yi`：上证指数成交额 + 深证成指成交额，单位亿元。
- `index_change_pct`：默认取上证指数涨跌幅。
- `sh_index_change_pct`：上证指数涨跌幅。
- `sz_index_change_pct`：深证成指涨跌幅。

`previous_market_turnover_yi` 优先读取本地前一交易日快照：

```text
outputs/market_cycle_YYYYMMDD/index_turnover_snapshot.csv
```

例如运行 `2026-06-30` 时，会先向前查找最近一个本地交易日目录，如 `outputs/market_cycle_20260629/index_turnover_snapshot.csv`。如果本地文件存在，就直接使用里面的上证指数、深证成指成交额合计作为前一交易日两市成交额。

只有本地前一日快照不存在时，才走外部指数历史日 K 兜底链：

1. 东方财富指数历史 K 线。
2. 腾讯指数历史 K 线。
3. 百度股市通指数历史 K 线。
4. 通达信 `mootdx` 指数历史 K 线。

注意：不是所有兜底源都提供历史成交额。例如腾讯指数历史 K 线当前可以提供日期和 OHLC，但不提供可直接用于两市成交额计算的 `amount_yuan`。这种情况下，系统只使用它辅助识别交易日和指数涨跌幅，不会把成交量误当成交额；前一交易日成交额仍保持为空，不使用估算值填充。
