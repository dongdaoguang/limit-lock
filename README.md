# Limit Lock 打板策略工具说明

本项目按“市场周期 -> 候选股票池”的顺序生成次日打板候选，并在候选股票池阶段对初筛股票现场生成 K 线复评。题材板块选择模块已从主策略路径移除，候选股票池只使用市场周期闸门和当日涨停池自动聚合的同方向上下文。

## 输出目录

所有产物按交易日期组织：

```text
outputs/
  20260630/
    1_market_cycle/
    3_intraday_candidates/
    3_1_stock_kline_analysis/
    4_candidate_validation/
    kline_cache/
```

代码不再读取旧的 `outputs/market_cycle_YYYYMMDD`、`outputs/theme_selection_YYYYMMDD` 等扁平目录。

## 基本运行方式

所有命令建议在项目根目录执行，并显式指定 `PYTHONPATH=src`：

```bash
PYTHONPATH=src python3 scripts/run_market_cycle.py --date 2026-06-30 --output-root outputs
PYTHONPATH=src python3 scripts/run_intraday_candidates.py --date 2026-06-30 --output-root outputs
PYTHONPATH=src python3 scripts/run_candidate_validation.py --selection-date 2026-06-30 --validation-date 2026-07-01 --output-root outputs
```

市场周期工具也支持按日期区间批量跑，并自动跳过周末和涨停/跌停/炸板池均为空的非交易日：

```bash
PYTHONPATH=src python3 scripts/run_market_cycle.py --start-date 2026-06-28 --end-date 2026-07-02 --output-root outputs
```

如果你明确想强制跑某个日期，可以加：

```bash
PYTHONPATH=src python3 scripts/run_market_cycle.py --date 2026-06-28 --output-root outputs --no-skip-non-trading-days
```

连板晋级率统计可以随时增量更新：

```bash
PYTHONPATH=src python3 scripts/update_promotion_stats.py --output-root outputs
```

默认写入 `outputs/limit_up_promotion_stats.csv`，重复执行会按交易日覆盖更新，不会重复追加。

推荐顺序：

1. 先跑市场周期工具，生成涨停池、跌停池、炸板池、市场宽度等基础数据。
2. 再跑候选股票池工具：脚本会自动准备候选股票 K 线缓存，先初筛，再对初筛 shortlist 现场生成 K 线复评，最后合成最终候选池。
3. 第二个交易日跑市场周期工具后，可以跑验证工具，检查上一交易日推荐股票是否封板以及封板质量。

## 1. 市场周期工具

脚本：

```bash
PYTHONPATH=src python3 scripts/run_market_cycle.py --date 2026-06-30 --output-root outputs
```

可选参数：

```bash
--max-workers 4
--log-level INFO
--refresh-market-snapshot
--start-date 2026-06-28 --end-date 2026-07-02
--no-skip-non-trading-days
```

作用：

- 获取涨停池、跌停池、炸板池。
- 获取全市场快照与市场宽度。
- 获取指数成交额快照。
- 判断短线情绪小周期、攻击强度、是否允许交易、建议仓位。
- 判断市场环境大周期，并作为总仓位上限和策略白名单过滤器。

主要输出目录：

```text
outputs/20260630/1_market_cycle/
```

关键文件：

```text
result.json
manifest.json
limit_up_pool.csv
limit_down_pool.csv
failed_limit_up_pool.csv
previous_limit_feedback.csv
market_breadth_snapshot.csv
index_turnover_snapshot.csv
market_cycle_decision_trace.csv
```

`result.json` 中同时包含：

```text
regime / score                         短线情绪小周期
macro_regime / macro_score             市场环境大周期
macro_position_limit                   大周期总仓位上限
max_position_pct                       min(小周期建议仓位, 大周期仓位上限)
signals.macro_cycle                    大周期 M1-M5 因子、平滑值、得分和历史路径
```

下游依赖：

- 候选股票池工具会读取 `result.json`、涨停池、炸板池、负反馈、跌停池等文件。

## 2. 候选股票池工具

候选股票池工具会自动准备原始 K 线缓存，再生成最终候选池。

脚本：

```bash
PYTHONPATH=src python3 scripts/run_intraday_candidates.py --date 2026-06-30 --output-root outputs
```

前置条件：

```text
outputs/20260630/1_market_cycle/result.json
outputs/20260630/1_market_cycle/limit_up_pool.csv
```

如果 `outputs/20260630/kline_cache/all_candidate_kline.csv` 不存在，脚本会自动调用 mootdx 抓取候选股票日 K 线，并写入 `outputs/20260630/kline_cache/`。

作用：

- 第一阶段：只用市场周期、同方向强度、个股地位、封板质量做初筛。
- 第二阶段：对初筛 shortlist 从原始 K 线 CSV 现场生成 K 线复评。
- 第三阶段：合成最终分数、候选等级和次日封板概率。

主要输出目录：

```text
outputs/20260630/3_intraday_candidates/
outputs/20260630/3_1_stock_kline_analysis/
```

候选池关键文件：

```text
outputs/20260630/3_intraday_candidates/result.json
outputs/20260630/3_intraday_candidates/manifest.json
outputs/20260630/3_intraday_candidates/candidates.csv
outputs/20260630/3_intraday_candidates/top5_recommendations.csv
outputs/20260630/3_intraday_candidates/intraday_candidates_decision_trace.csv
```

其中 `top5_recommendations.csv` 是后续做次日准确率验证的轻量文件，只保留最终推荐前 5 只 `core/watch` 股票。

K 线复评关键文件：

```text
outputs/20260630/3_1_stock_kline_analysis/result.json
outputs/20260630/3_1_stock_kline_analysis/manifest.json
outputs/20260630/3_1_stock_kline_analysis/stock_kline_analysis.csv
outputs/20260630/3_1_stock_kline_analysis/stock_kline_analysis_decision_trace.csv
```

可选参数：

```bash
--kline-csv path/to/all_candidate_kline.csv
--log-level INFO
```

注意：

- 候选股票池不会读取预先分析好的 K 线结果。
- 默认情况下，候选股票池会自动补齐原始 K 线缓存；传入 `--kline-csv` 时则使用指定文件。
- K 线复评一定是在候选初筛后，根据 shortlist 现场生成。

## 3. 候选验证工具

候选验证工具用于把 T 日输出的前 5 只推荐股，与 T+1 日真实涨停、炸板、市场快照数据对齐，验证“是否封板”和“封板质量怎么样”。

常用命令：

```bash
PYTHONPATH=src python3 scripts/run_candidate_validation.py --selection-date 2026-06-30 --validation-date 2026-07-01 --output-root outputs
```

如果要验证自定义推荐文件，可以传入 `--selection-csv`：

```bash
PYTHONPATH=src python3 scripts/run_candidate_validation.py \
  --selection-date 2026-06-30 \
  --validation-date 2026-07-01 \
  --selection-csv outputs/20260630/3_intraday_candidates/top5_recommendations.csv \
  --output-root outputs
```

实际使用顺序：

1. T 日收盘后，依次运行市场周期、候选股票池工具，生成 `top5_recommendations.csv`。
2. T+1 日收盘后，先运行 T+1 日市场周期工具，生成当天涨停池、炸板池和全市场快照。
3. 再运行候选验证工具，用 T 日推荐列表和 T+1 日真实数据生成验证结果。

前置条件：

```text
outputs/20260630/3_intraday_candidates/top5_recommendations.csv
outputs/20260701/1_market_cycle/limit_up_pool.csv
outputs/20260701/1_market_cycle/failed_limit_up_pool.csv
outputs/20260701/1_market_cycle/market_breadth_snapshot.csv
```

作用：

- 验证上一交易日推荐的前 5 只股票，次日是否封住涨停。
- 区分封住涨停、触板炸板、未触板但上涨、未触板走弱等结果。
- 对封住涨停的股票给出封板质量等级和质量分，方便后续回测命中率和质量分布。

主要输出目录：

```text
outputs/20260701/4_candidate_validation/
```

关键文件：

```text
candidate_validation.csv
candidate_validation_summary.csv
manifest.json
```

`candidate_validation.csv` 是逐股明细，包含预测分数、预测封板概率、实际结果、封板质量、开板次数、封单强度、成交额等字段。

重点字段：

```text
validation_rank                     验证样本序号，默认按推荐 CSV 顺序排列
code / name                         股票代码和名称
predicted_rank                      T 日候选池推荐排名
predicted_score                     T 日最终候选分
predicted_close_limit_probability   T 日预测的次日封板概率
predicted_touch_limit_probability   T 日预测的次日触板概率
actual_outcome                      T+1 日真实结果
close_limit_hit                     T+1 日是否最终封住涨停
touch_limit_hit                     T+1 日盘中是否触及涨停
limit_quality_grade                 封板质量等级
limit_quality_score                 封板质量分，越高越强
validation_reason                   质量评分或未命中原因
```

`actual_outcome` 取值说明：

```text
closed_limit              进入涨停池，最终封住涨停
failed_limit              进入炸板池，盘中触板但没有封住
no_touch_strong_up        未触板，但当日涨幅大于等于 5%
no_touch_up               未触板，但当日上涨
no_touch_flat_or_down     未触板，平盘或小幅下跌
no_touch_weak_down        未触板，且当日跌幅大于等于 5%
no_touch_missing_snapshot 未找到当日市场快照
```

`limit_quality_grade` 取值说明：

```text
strong_sealed          强封，通常代表封板时间早、未开板、封单强
good_sealed            较好封板
divergence_resealed    分歧回封
weak_sealed            弱封板
failed_limit_opened    触板炸板
no_touch               未触及涨停
```

`candidate_validation_summary.csv` 是当日汇总，包含样本数、封板命中率、触板率、炸板数量、平均质量分等指标。

重点字段：

```text
sample_count                验证样本数量
close_limit_hits            最终封住涨停数量
touch_limit_hits            盘中触及涨停数量
failed_limit_count          炸板数量
no_touch_count              未触板数量
close_limit_hit_rate_pct    封板命中率
touch_limit_hit_rate_pct    触板率
strong_quality_count        强封数量
avg_limit_quality_score     平均封板质量分
hit_codes                   封板命中的股票代码
failed_limit_codes          炸板股票代码
```

快速查看验证汇总：

```bash
python3 -c "import csv; rows=list(csv.DictReader(open('outputs/20260701/4_candidate_validation/candidate_validation_summary.csv', encoding='utf-8-sig'))); print(rows[0])"
```

## 快速检查

运行测试：

```bash
PYTHONPATH=src python3 -m unittest discover tests
```

只检查语法编译：

```bash
PYTHONPYCACHEPREFIX=.pycache_compile python3 -m compileall src/limit_lock scripts
```

查看某天最终候选：

```bash
python3 -c "import csv; rows=list(csv.DictReader(open('outputs/20260630/3_intraday_candidates/top5_recommendations.csv', encoding='utf-8-sig'))); print(rows)"
```
