# MarketCycle 模块说明

`MarketCycle` 是打板流程的第一个模块。它不直接决定买哪只股票，只判断当前市场是否允许继续进入题材和个股筛选。

## 日度运行

市场周期模块现在支持自己拉数据。运行：

```bash
PYTHONPATH=src python3 scripts/run_market_cycle.py --date 2026-06-30
```

入口脚本支持并行抓取互不依赖的数据组：

```bash
PYTHONPATH=src python3 scripts/run_market_cycle.py --date 2026-06-30 --max-workers 4 --log-level INFO
```

并行策略：

- 东方财富涨停池、跌停池、炸板池属于同一数据组，组内保持串行和限速，避免触发风控。
- 全市场快照、指数 K 线、指数成交额属于独立数据组，可以与限价池组并行。
- 如果当天目录已经存在 `market_breadth_snapshot.csv`，会优先读取本地 CSV 并跳过外部全市场快照接口；一天内重复运行不会反复拉全市场快照。
- 如果盘中提前跑过、收盘后需要重拉全市场快照，可以加 `--refresh-market-snapshot` 强制忽略当天缓存。
- 如果本地已有前一交易日 `index_turnover_snapshot.csv`，会优先使用本地文件并跳过指数 K 线拉取。
- `previous_limit_feedback` 依赖今日涨停池、全市场快照和指数 K 线，因此会在前置数据组完成后再生成。

它会创建：

```text
outputs/market_cycle_20260630/
```

目录里会包含：

- `limit_up_pool.csv`：东方财富涨停池标准化明细。
- `limit_down_pool.csv`：东方财富跌停池标准化明细。
- `limit_down_detected_from_snapshot.csv`：从全市场快照按真实跌停价反算的触及/收于跌停价股票；周期评分只使用其中当前/收盘仍在跌停价的记录。
- `failed_limit_up_pool.csv`：东方财富炸板池标准化明细。
- `market_breadth_snapshot.csv`：全 A 市场宽度快照明细。
- `index_turnover_snapshot.csv`：上证指数、深证成指成交额快照。
- `previous_limit_feedback.csv`：昨日涨停股今日反馈明细。
- `market_cycle_decision_trace.csv`：周期判断评分过程和结论留痕。
- `run_market_cycle.log`：本次运行的关键步骤日志，包含每个数据组和关键文件写入的开始、结束、耗时、核心行数。
- `input.json`：归一化后的市场周期输入。
- `result.json`：市场周期判断结果，供下一个模块读取。
- `manifest.json`：本次运行的文件清单。

接口原始响应只在内存中解析，不再落盘为原始 JSON 文件；需要人工核对的输入数据包统一保存为 CSV。

强制刷新全市场快照：

```bash
PYTHONPATH=src python3 scripts/run_market_cycle.py --date 2026-06-30 --refresh-market-snapshot
```

## 输入结构

核心输入类：`MarketBreadthInput`

```python
from limit_lock.market_cycle import MarketBreadthInput

data = MarketBreadthInput(
    trade_date="2026-06-30",
    limit_up_count=92,
    limit_down_count=1,
    failed_limit_up_count=12,
    highest_consecutive_boards=7,
    avg_next_day_premium_pct=4.5,
    promotion_rate_pct=48.0,
    advancers=3600,
    decliners=1100,
    market_turnover_yi=11000,
    previous_market_turnover_yi=9300,
    index_change_pct=1.2,
    high_board_negative_count=0,
)
```

## 输出结构

核心输出类：`MarketCycleResult`

```python
from limit_lock.market_cycle import MarketCycleAnalyzer

result = MarketCycleAnalyzer().analyze(data)
print(result.to_dict())
```

输出字段：

- `regime`：市场周期，分为 `冰点`、`退潮`、`混沌`、`修复`、`主升`。
- `attack_level`：攻击强度，分为 `空仓`、`防守`、`轻仓试错`、`标准出手`、`积极出手`。
- `allow_trade`：是否允许进入下一个模块。
- `max_position_pct`：当前周期下单票仓位上限。
- `risk_flags`：主要风险。
- `next_context`：给 `ThemeSelection` 使用的上下文。

## 下游契约

后续题材模块只需要读取：

```python
context = result.next_context

if context["allow_trade"]:
    # 进入题材选择模块
    pass
```

第一版重点不是追求复杂，而是保证每次交易前先问同一个问题：市场周期是否支持打板。
