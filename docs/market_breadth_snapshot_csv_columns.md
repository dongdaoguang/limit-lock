# market_breadth_snapshot.csv 字段说明

本文档说明 `outputs/market_cycle_20260630/market_breadth_snapshot.csv` 每一列的含义、单位、来源字段和使用注意事项。

对应数据包：

- 数据包名称：`market_breadth_snapshot`
- 数据来源：优先东方财富全 A 快照接口 `eastmoney_all_a_snapshot`；若该接口断连，使用 AkShare 代码名册 + 腾讯实时行情兜底
- CSV 文件：`outputs/market_cycle_20260630/market_breadth_snapshot.csv`
- 样本日期：`2026-06-30`

## 1. 重要说明

`market_breadth_snapshot.csv` 是全市场行情快照明细，用于计算市场宽度，例如上涨家数、下跌家数、平盘家数、主板 10cm 样本宽度等。

它是实时或准实时快照，不是收盘后复权历史行情。用于盘中判断时，它代表脚本运行时刻的市场状态；用于盘后复盘时，建议在收盘后重新拉取一次。

当前 CSV 保留全 A 范围，包括主板、创业板、科创板、北交所等。市场周期模块计算主板 10cm 宽度时，会使用 `is_main_board_10cm=true` 的样本。

如果东方财富全 A 快照接口临时断连，脚本会使用腾讯实时行情兜底。此时 manifest 的 `source` 会显示为 `tencent_realtime_quote_with_akshare_code_list`，并记录 `fallback_reason`。

## 2. 字段总览

| 字段 | 说明 |
| --- | --- |
| `trade_date` | 当前交易日期 |
| `sequence` | 快照返回顺序 |
| `code` | 股票代码 |
| `name` | 股票名称 |
| `market_segment` | 市场分层 |
| `latest_price` | 最新价，元 |
| `change_pct` | 涨跌幅，百分比 |
| `change_amount` | 涨跌额，元 |
| `volume` | 成交量 |
| `amount_yuan` | 成交额，元 |
| `turnover_pct` | 换手率，百分比 |
| `open` | 今日开盘价，元 |
| `high` | 今日最高价，元 |
| `low` | 今日最低价，元 |
| `previous_close` | 昨收价，元 |
| `float_market_cap_yuan` | 流通市值，元 |
| `total_market_cap_yuan` | 总市值，元 |
| `is_main_board_10cm` | 是否属于主板 10cm 样本 |
| `is_st_or_delisting` | 是否为 ST、PT 或退市相关名称 |
| `breadth_status` | 宽度状态 |
| `source` | 数据来源标识 |

## 3. market_segment 规则

| 值 | 含义 |
| --- | --- |
| `main_board_sh` | 沪市主板 |
| `main_board_sz` | 深市主板 |
| `chinext` | 创业板 |
| `star_market` | 科创板 |
| `beijing_exchange` | 北交所 |
| `other` | 其他或无法识别 |

## 4. breadth_status 规则

| 值 | 含义 |
| --- | --- |
| `up` | `change_pct > 0` |
| `down` | `change_pct < 0` |
| `flat` | `change_pct = 0` |
| `unknown` | 快照没有可用涨跌幅 |

## 5. 在周期判断中的用途

这个数据包主要支持：

- `advancers`：主板 10cm 样本上涨家数。
- `decliners`：主板 10cm 样本下跌家数。
- `breadth_ratio`：上涨家数 / 上涨下跌合计。
- `snapshot_fallback_used`：当真实涨停池或炸板池不可用时，是否启用快照估算。

注意：涨停、炸板优先使用真实专题池数据。跌停风险会额外使用 `market_breadth_snapshot.csv` 反算真实跌停价，生成 `limit_down_detected_from_snapshot.csv`，用于补充东方财富跌停池可能遗漏的“触及/收于跌停价但未进入专题池”的股票。
