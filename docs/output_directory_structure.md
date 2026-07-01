# Output Directory Structure

从本版本开始，工作流输出按“交易日期 / 模块编号”组织，不再读取或写入旧的 `module_YYYYMMDD` 扁平目录。

以 `2026-06-30` 为例：

```text
outputs/
  20260630/
    1_market_cycle/
      input.json
      result.json
      manifest.json
      limit_up_pool.csv
      limit_down_pool.csv
      failed_limit_up_pool.csv
      previous_limit_feedback.csv
      market_breadth_snapshot.csv
      index_turnover_snapshot.csv
      market_cycle_decision_trace.csv

    2_theme_selection/
      input.json
      result.json
      manifest.json
      theme_candidates.csv
      theme_selection_decision_trace.csv

    3_intraday_candidates/
      input.json
      result.json
      manifest.json
      candidates.csv
      intraday_candidates_decision_trace.csv

    3_1_stock_kline_analysis/
      input.json
      result.json
      manifest.json
      stock_kline_analysis.csv
      stock_kline_analysis_decision_trace.csv

    4_candidate_validation/
      manifest.json
      candidate_validation.csv
      candidate_validation_summary.csv

    kline_cache/
      all_candidate_kline.csv
      coverage_report.csv
      {code}_kline.csv
```

模块依赖关系：

1. `2_theme_selection` 只读取同日期的 `1_market_cycle`。
2. `3_intraday_candidates` 只读取同日期的 `1_market_cycle` 和 `2_theme_selection`。
3. `3_intraday_candidates` 初筛后，会根据 shortlist 现场生成 `3_1_stock_kline_analysis`，不读取预先分析好的 K 线结果。
4. 原始 K 线缓存默认放在同日期的 `kline_cache` 目录。
5. `4_candidate_validation` 读取上一交易日的 `3_intraday_candidates/top5_recommendations.csv`，并读取验证日的 `1_market_cycle` 判断是否封板和封板质量。

常用命令：

```bash
PYTHONPATH=src python3 scripts/run_market_cycle.py --date 2026-06-30 --output-root outputs
PYTHONPATH=src python3 scripts/run_theme_selection.py --date 2026-06-30 --output-root outputs
PYTHONPATH=src python3 scripts/run_intraday_candidates.py --date 2026-06-30 --output-root outputs
PYTHONPATH=src python3 scripts/run_candidate_validation.py --selection-date 2026-06-30 --validation-date 2026-07-01 --output-root outputs
```
