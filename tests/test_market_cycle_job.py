import unittest
import tempfile
from pathlib import Path

from limit_lock.market_cycle_job import (
    build_market_cycle_decision_trace_rows,
    build_market_breadth_input,
    DailyMarketCycleJob,
    detect_limit_down_rows_from_snapshot,
    enrich_market_breadth_input_with_macro_context,
    extract_index_snapshot_metrics,
    extract_index_metrics,
    find_local_previous_index_turnover_snapshot,
    load_market_cycle_history_inputs,
    load_local_index_turnover_snapshot,
    load_local_market_breadth_snapshot,
    normalize_failed_limit_up_pool_rows,
    normalize_index_turnover_snapshot_rows,
    normalize_limit_down_pool_rows,
    normalize_limit_up_pool_rows,
    normalize_market_breadth_snapshot_rows,
    normalize_previous_limit_feedback_rows,
    parse_tencent_index_kline_rows,
    parse_tencent_index_quote_text,
    parse_tencent_quote_text,
    summarize_index_turnover_snapshot,
    summarize_market_breadth_snapshot,
)
from limit_lock.output_paths import market_cycle_output_dir


class MarketCycleJobTest(unittest.TestCase):
    def test_builds_input_from_snapshot_fallback(self):
        payloads = {
            "limit_up": {"data": None},
            "limit_down": {"data": None},
            "failed_limit_up": {"data": None},
            "previous_limit_up": {},
            "previous_trade_date": None,
            "index_klines": {},
            "index_snapshot": {
                "sh000001": {"data": {"f48": 1000000000000, "f170": 120}},
                "sz399001": {"data": {"f48": 2000000000000, "f170": 80}},
            },
            "all_a_snapshot": {
                "rows": [
                    {"f12": "000001", "f14": "平安银行", "f3": 10.0, "f15": 11, "f18": 10},
                    {"f12": "000002", "f14": "万科A", "f3": -10.0, "f15": 10, "f18": 10},
                    {"f12": "000003", "f14": "ST样本", "f3": 5.0, "f15": 10, "f18": 10},
                    {"f12": "600001", "f14": "样本A", "f3": 2.0, "f15": 11, "f18": 10},
                ]
            },
        }

        result = build_market_breadth_input("2026-06-30", payloads)

        self.assertEqual(result.limit_up_count, 1)
        self.assertEqual(result.limit_down_count, 1)
        self.assertEqual(result.failed_limit_up_count, 1)
        self.assertEqual(result.market_turnover_yi, 30000.0)
        self.assertEqual(result.index_change_pct, 1.2)
        self.assertTrue(result.metadata["data_quality"]["snapshot_fallback_used"])

    def test_builds_market_cycle_decision_trace_rows(self):
        from limit_lock.market_cycle import MarketBreadthInput, MarketCycleAnalyzer

        result = MarketCycleAnalyzer().analyze(
            MarketBreadthInput(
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
            )
        )

        rows = build_market_cycle_decision_trace_rows(result)

        self.assertEqual(len(rows), 16)
        self.assertEqual(rows[0]["indicator"], "F1_limit_up_rate")
        self.assertEqual(rows[0]["row_type"], "component")
        self.assertNotIn("F8_advancer_rate", [row["indicator"] for row in rows])
        self.assertEqual(rows[8]["indicator"], "bear_score")
        self.assertNotIn("F8", rows[8]["input_value"])
        self.assertEqual(rows[9]["indicator"], "sentiment_total")
        self.assertEqual(rows[9]["result_value"], result.score)
        self.assertEqual(rows[10]["indicator"], "history_path_factors")
        self.assertEqual(rows[12]["indicator"], "regime")
        self.assertEqual(rows[12]["result_value"], result.regime)
        self.assertEqual(rows[13]["indicator"], "macro_cycle")
        self.assertEqual(rows[15]["indicator"], "trade_policy")

    def test_loads_market_cycle_history_inputs(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            previous_dir = market_cycle_output_dir(temp_dir, "2026-06-29")
            previous_dir.mkdir(parents=True)
            (previous_dir / "input.json").write_text(
                "{"
                '"trade_date": "2026-06-29",'
                '"limit_up_count": 20,'
                '"limit_down_count": 5,'
                '"failed_limit_up_count": 10,'
                '"highest_consecutive_boards": 3,'
                '"advancers": 1200,'
                '"decliners": 2600,'
                '"metadata": {"snapshot_main_board_count": 3800}'
                "}",
                encoding="utf-8",
            )
            today_dir = market_cycle_output_dir(temp_dir, "2026-06-30")
            today_dir.mkdir(parents=True)
            (today_dir / "input.json").write_text(
                "{"
                '"trade_date": "2026-06-30",'
                '"limit_up_count": 99,'
                '"limit_down_count": 1,'
                '"failed_limit_up_count": 8,'
                '"highest_consecutive_boards": 7'
                "}",
                encoding="utf-8",
            )

            inputs = load_market_cycle_history_inputs(temp_dir, "2026-06-30")

        self.assertEqual(len(inputs), 1)
        self.assertEqual(inputs[0].trade_date, "2026-06-29")
        self.assertEqual(inputs[0].metadata["snapshot_main_board_count"], 3800)

    def test_enriches_macro_context_with_csv_history_ma20(self):
        from limit_lock.market_cycle import MarketBreadthInput

        with tempfile.TemporaryDirectory() as temp_dir:
            for day in range(1, 20):
                trade_date = f"2026-06-{day:02d}"
                snapshot_dir = market_cycle_output_dir(temp_dir, trade_date)
                snapshot_dir.mkdir(parents=True)
                (snapshot_dir / "market_breadth_snapshot.csv").write_text(
                    "trade_date,sequence,code,name,market_segment,latest_price,change_pct,change_amount,volume,"
                    "amount_yuan,turnover_pct,open,high,low,previous_close,float_market_cap_yuan,"
                    "total_market_cap_yuan,is_main_board_10cm,is_st_or_delisting,breadth_status,source\n"
                    f"{trade_date},1,000001,平安银行,main_board_sz,{10 + day * 0.1},1.0,0.1,100,"
                    "100000000,1.0,10.0,10.0,10.0,10.0,1000000000,"
                    "1000000000,True,False,up,test\n",
                    encoding="utf-8",
                )
            market_input = MarketBreadthInput(
                trade_date="2026-06-20",
                limit_up_count=1,
                limit_down_count=0,
                failed_limit_up_count=0,
                highest_consecutive_boards=1,
            )
            payloads = {
                "all_a_snapshot": {
                    "rows": [
                        {
                            "f12": "000001",
                            "f14": "平安银行",
                            "f2": 12.5,
                            "f3": 1.0,
                            "f4": 0.1,
                            "f5": 100,
                            "f6": 100000000,
                            "f8": 1.0,
                            "f15": 12.5,
                            "f16": 12.0,
                            "f17": 12.1,
                            "f18": 12.0,
                        }
                    ]
                },
                "index_snapshot": {"rows": []},
            }

            result = enrich_market_breadth_input_with_macro_context(
                market_input,
                payloads,
                temp_dir,
                "2026-06-20",
            )

        self.assertEqual(result.macro_total_count, 1)
        self.assertEqual(result.macro_above_ma20_count, 1)
        self.assertEqual(result.metadata["macro_ma20_sample_count"], 1)

    def test_tencent_index_kline_rows_do_not_fake_amount(self):
        payload = {
            "code": 0,
            "data": {
                "sh000001": {
                    "day": [
                        ["2026-06-29", "4026.690", "4073.900", "4075.330", "3992.550", "659199936.000"],
                        ["2026-06-30", "4058.170", "4094.400", "4097.420", "4052.170", "598412203.000"],
                    ]
                }
            },
        }

        rows = parse_tencent_index_kline_rows(payload, "sh000001")

        self.assertEqual(rows[1]["date"], "2026-06-30")
        self.assertEqual(rows[1]["change_pct"], 0.5)
        self.assertIsNone(rows[1]["amount_yuan"])

    def test_index_metrics_use_snapshot_current_turnover_when_kline_amount_missing(self):
        index_klines = {
            "sh000001": {
                "rows": [
                    {"date": "2026-06-29", "close": 4073.9, "change_pct": 1.1, "amount_yuan": None},
                    {"date": "2026-06-30", "close": 4094.4, "change_pct": 0.5, "amount_yuan": None},
                ],
                "source": "tencent_index_kline",
            },
            "sz399001": {
                "rows": [
                    {"date": "2026-06-29", "close": 15812.87, "change_pct": 0.2, "amount_yuan": None},
                    {"date": "2026-06-30", "close": 16205.56, "change_pct": 2.48, "amount_yuan": None},
                ],
                "source": "tencent_index_kline",
            },
        }
        index_snapshot = {
            "rows": [
                {"index_symbol": "sh000001", "amount_yuan": 1000000000000, "change_pct": 0.5},
                {"index_symbol": "sz399001", "amount_yuan": 2000000000000, "change_pct": 2.48},
            ]
        }

        metrics = extract_index_metrics(index_klines, "2026-06-30", index_snapshot)

        self.assertEqual(metrics["market_turnover_yi"], 30000.0)
        self.assertIsNone(metrics["previous_market_turnover_yi"])
        self.assertEqual(metrics["index_change_pct"], 0.5)

    def test_index_metrics_prefer_local_previous_turnover_snapshot(self):
        index_klines = {
            "sh000001": {
                "rows": [
                    {"date": "2026-06-29", "close": 4073.9, "change_pct": 1.1, "amount_yuan": 900000000000},
                    {"date": "2026-06-30", "close": 4094.4, "change_pct": 0.5, "amount_yuan": 1000000000000},
                ],
            },
            "sz399001": {
                "rows": [
                    {"date": "2026-06-29", "close": 15812.87, "change_pct": 0.2, "amount_yuan": 800000000000},
                    {"date": "2026-06-30", "close": 16205.56, "change_pct": 2.48, "amount_yuan": 2000000000000},
                ],
            },
        }
        previous_index_snapshot = {
            "rows": [
                {"index_symbol": "sh000001", "amount_yuan": 1500000000000, "change_pct": 1.1},
                {"index_symbol": "sz399001", "amount_yuan": 2500000000000, "change_pct": 0.2},
            ],
            "source": "local_index_turnover_snapshot_csv",
        }

        metrics = extract_index_metrics(
            index_klines,
            "2026-06-30",
            {},
            previous_index_snapshot,
        )

        self.assertEqual(metrics["market_turnover_yi"], 30000.0)
        self.assertEqual(metrics["previous_market_turnover_yi"], 40000.0)
        self.assertEqual(metrics["previous_market_turnover_source"], "local_index_turnover_snapshot_csv")

    def test_loads_local_index_turnover_snapshot_csv(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            snapshot_dir = market_cycle_output_dir(temp_dir, "2026-06-29")
            snapshot_dir.mkdir(parents=True)
            (snapshot_dir / "index_turnover_snapshot.csv").write_text(
                "trade_date,index_symbol,amount_yuan,change_pct\n"
                "2026-06-29,sh000001,1000000000000,1.1\n"
                "2026-06-29,sz399001,2000000000000,0.2\n",
                encoding="utf-8",
            )

            payload = load_local_index_turnover_snapshot(temp_dir, "2026-06-29")

        self.assertEqual(payload["source"], "local_index_turnover_snapshot_csv")
        self.assertEqual(len(payload["rows"]), 2)
        self.assertEqual(payload["rows"][0]["index_symbol"], "sh000001")

    def test_finds_local_previous_index_turnover_snapshot(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            snapshot_dir = market_cycle_output_dir(temp_dir, "2026-06-29")
            snapshot_dir.mkdir(parents=True)
            (snapshot_dir / "index_turnover_snapshot.csv").write_text(
                "trade_date,index_symbol,amount_yuan,change_pct\n"
                "2026-06-29,sh000001,1000000000000,1.1\n"
                "2026-06-29,sz399001,2000000000000,0.2\n",
                encoding="utf-8",
            )

            payload = find_local_previous_index_turnover_snapshot(temp_dir, "2026-06-30")

        self.assertEqual(payload["trade_date"], "2026-06-29")
        self.assertEqual(payload["source"], "local_index_turnover_snapshot_csv")
        self.assertEqual(len(payload["rows"]), 2)

    def test_loads_local_market_breadth_snapshot_csv(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            snapshot_dir = market_cycle_output_dir(temp_dir, "2026-06-30")
            snapshot_dir.mkdir(parents=True)
            (snapshot_dir / "market_breadth_snapshot.csv").write_text(
                "trade_date,sequence,code,name,market_segment,latest_price,change_pct,change_amount,volume,"
                "amount_yuan,turnover_pct,open,high,low,previous_close,float_market_cap_yuan,"
                "total_market_cap_yuan,is_main_board_10cm,is_st_or_delisting,breadth_status,source\n"
                "2026-06-30,1,605318,法狮龙,main_board_sh,112.86,-10.0,-12.54,100,"
                "782380000,5.36,125.4,125.4,112.86,125.4,14190000000,"
                "14190000000,True,False,decliner,tencent_realtime_quote\n",
                encoding="utf-8",
            )

            payload = load_local_market_breadth_snapshot(temp_dir, "2026-06-30")

        self.assertEqual(payload["source"], "local_market_breadth_snapshot_csv")
        self.assertEqual(len(payload["rows"]), 1)
        self.assertEqual(payload["rows"][0]["f12"], "605318")
        self.assertEqual(payload["rows"][0]["f2"], "112.86")
        self.assertEqual(payload["rows"][0]["f16"], "112.86")

    def test_detects_main_board_limit_down_from_snapshot(self):
        rows = detect_limit_down_rows_from_snapshot(
            "2026-06-30",
            [
                {
                    "f12": "605318",
                    "f14": "法狮龙",
                    "f2": 112.86,
                    "f3": -10.0,
                    "f6": 782380000,
                    "f8": 5.36,
                    "f16": 112.86,
                    "f18": 125.40,
                    "f20": 14190000000,
                    "f21": 14190000000,
                }
            ],
        )

        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["code"], "605318")
        self.assertEqual(rows[0]["calculated_limit_down_price"], 112.86)
        self.assertTrue(rows[0]["is_closed_at_limit_down"])

    def test_does_not_misclassify_chinext_down_ten_pct_as_limit_down(self):
        rows = detect_limit_down_rows_from_snapshot(
            "2026-06-30",
            [
                {
                    "f12": "300997",
                    "f14": "欢乐家",
                    "f2": 13.55,
                    "f3": -10.38,
                    "f16": 13.27,
                    "f18": 15.12,
                }
            ],
        )

        self.assertEqual(rows, [])

    def test_builds_input_counts_only_closed_detected_limit_down_rows(self):
        payloads = {
            "limit_up": {"data": {"pool": []}},
            "limit_down": {"data": {"pool": []}},
            "failed_limit_up": {"data": {"pool": []}},
            "previous_limit_up": {},
            "previous_trade_date": None,
            "index_klines": {},
            "index_snapshot": {
                "rows": [
                    {"index_symbol": "sh000001", "amount_yuan": 1000000000000, "change_pct": 0.5},
                    {"index_symbol": "sz399001", "amount_yuan": 2000000000000, "change_pct": 1.0},
                ]
            },
            "all_a_snapshot": {
                "rows": [
                    {
                        "f12": "605318",
                        "f14": "法狮龙",
                        "f2": 112.86,
                        "f3": -10.0,
                        "f15": 125.0,
                        "f16": 112.86,
                        "f18": 125.40,
                    },
                    {
                        "f12": "600001",
                        "f14": "样本A",
                        "f2": 9.50,
                        "f3": -5.0,
                        "f15": 10.0,
                        "f16": 9.00,
                        "f18": 10.00,
                    },
                ]
            },
        }

        result = build_market_breadth_input("2026-06-30", payloads)

        self.assertEqual(result.limit_down_count, 1)
        self.assertEqual(result.metadata["limit_down_detected_from_snapshot_count"], 2)
        self.assertEqual(result.metadata["limit_down_detected_closed_count"], 1)

    def test_ignores_zero_low_snapshot_for_limit_down_detection(self):
        rows = detect_limit_down_rows_from_snapshot(
            "2026-06-30",
            [
                {
                    "f12": "600001",
                    "f14": "样本A",
                    "f2": 10.0,
                    "f3": 0.0,
                    "f16": 0.0,
                    "f18": 10.0,
                }
            ],
        )

        self.assertEqual(rows, [])

    def test_market_breadth_collection_uses_local_snapshot_cache(self):
        class FakeFetcher:
            def __init__(self):
                self.snapshot_called = False

            def fetch_all_a_snapshot(self):
                self.snapshot_called = True
                raise AssertionError("fetch_all_a_snapshot should be skipped")

        with tempfile.TemporaryDirectory() as temp_dir:
            output_dir = market_cycle_output_dir(temp_dir, "2026-06-30")
            output_dir.mkdir(parents=True)
            (output_dir / "market_breadth_snapshot.csv").write_text(
                "trade_date,sequence,code,name,market_segment,latest_price,change_pct,change_amount,volume,"
                "amount_yuan,turnover_pct,open,high,low,previous_close,float_market_cap_yuan,"
                "total_market_cap_yuan,is_main_board_10cm,is_st_or_delisting,breadth_status,source\n"
                "2026-06-30,1,605318,法狮龙,main_board_sh,112.86,-10.0,-12.54,100,"
                "782380000,5.36,125.4,125.4,112.86,125.4,14190000000,"
                "14190000000,True,False,decliner,tencent_realtime_quote\n",
                encoding="utf-8",
            )
            fetcher = FakeFetcher()

            payloads = DailyMarketCycleJob(fetcher=fetcher)._collect_market_breadth_payload(
                "2026-06-30",
                Path(temp_dir),
                output_dir,
            )

            self.assertFalse(fetcher.snapshot_called)
            self.assertEqual(payloads["all_a_snapshot"]["source"], "local_market_breadth_snapshot_csv")
            self.assertTrue(Path(payloads["csv_files"]["limit_down_detected_from_snapshot"]).exists())

    def test_market_breadth_collection_can_force_refresh_snapshot_cache(self):
        class FakeFetcher:
            def __init__(self):
                self.snapshot_called = False

            def fetch_all_a_snapshot(self):
                self.snapshot_called = True
                return {
                    "rows": [
                        {
                            "f12": "605318",
                            "f14": "法狮龙",
                            "f2": 112.86,
                            "f3": -10.0,
                            "f16": 112.86,
                            "f18": 125.40,
                        }
                    ],
                    "source": "fake_realtime_quote",
                }

        with tempfile.TemporaryDirectory() as temp_dir:
            output_dir = market_cycle_output_dir(temp_dir, "2026-06-30")
            output_dir.mkdir(parents=True)
            (output_dir / "market_breadth_snapshot.csv").write_text(
                "trade_date,sequence,code,name,market_segment,latest_price,change_pct,change_amount,volume,"
                "amount_yuan,turnover_pct,open,high,low,previous_close,float_market_cap_yuan,"
                "total_market_cap_yuan,is_main_board_10cm,is_st_or_delisting,breadth_status,source\n"
                "2026-06-30,1,000001,平安银行,main_board_sz,10.0,0.0,0.0,100,"
                "100000000,1.0,10.0,10.0,10.0,10.0,1000000000,"
                "1000000000,True,False,flat,tencent_realtime_quote\n",
                encoding="utf-8",
            )
            fetcher = FakeFetcher()

            payloads = DailyMarketCycleJob(
                fetcher=fetcher,
                refresh_market_snapshot=True,
            )._collect_market_breadth_payload("2026-06-30", Path(temp_dir), output_dir)

            self.assertTrue(fetcher.snapshot_called)
            self.assertEqual(payloads["all_a_snapshot"]["source"], "fake_realtime_quote")

    def test_collect_payloads_skips_index_klines_when_local_previous_turnover_exists(self):
        class FakeFetcher:
            def __init__(self):
                self.index_klines_called = False

            def fetch_limit_pool(self, pool_name, trade_date):
                if pool_name == "limit_up":
                    return {"data": {"pool": [{"c": "600001", "n": "样本A", "lbc": 1}]}}
                return {"data": {"pool": []}}

            def fetch_all_a_snapshot(self):
                return {
                    "rows": [
                        {
                            "f12": "600001",
                            "f14": "样本A",
                            "f2": 11.0,
                            "f3": 1.0,
                            "f15": 11.0,
                            "f18": 10.9,
                        }
                    ]
                }

            def fetch_index_turnover_snapshot(self):
                return {
                    "rows": [
                        {"index_symbol": "sh000001", "amount_yuan": 1000000000000, "change_pct": 0.5},
                        {"index_symbol": "sz399001", "amount_yuan": 2000000000000, "change_pct": 2.48},
                    ]
                }

            def fetch_index_klines(self):
                self.index_klines_called = True
                raise AssertionError("fetch_index_klines should be skipped")

        with tempfile.TemporaryDirectory() as temp_dir:
            previous_dir = market_cycle_output_dir(temp_dir, "2026-06-29")
            previous_dir.mkdir(parents=True)
            (previous_dir / "index_turnover_snapshot.csv").write_text(
                "trade_date,index_symbol,amount_yuan,change_pct\n"
                "2026-06-29,sh000001,1000000000000,1.1\n"
                "2026-06-29,sz399001,2000000000000,0.2\n",
                encoding="utf-8",
            )
            output_dir = market_cycle_output_dir(temp_dir, "2026-06-30")
            output_dir.mkdir(parents=True)
            fetcher = FakeFetcher()

            payloads = DailyMarketCycleJob(fetcher=fetcher)._collect_payloads("2026-06-30", Path(temp_dir), output_dir)

        self.assertFalse(fetcher.index_klines_called)
        self.assertEqual(payloads["previous_index_turnover_snapshot"]["trade_date"], "2026-06-29")
        self.assertEqual(len(payloads["previous_index_turnover_snapshot"]["rows"]), 2)


class LimitUpPoolCsvRowsTest(unittest.TestCase):
    def test_normalizes_eastmoney_limit_up_pool_rows(self):
        payload = {
            "rc": 0,
            "data": {
                "pool": [
                    {
                        "c": "002638",
                        "m": 0,
                        "n": "勤上股份",
                        "p": 4420,
                        "zdp": 9.95,
                        "amount": 94783219,
                        "ltsz": 5978845639.78,
                        "tshare": 6349747035.84,
                        "hs": 1.59,
                        "lbc": 2,
                        "fbt": 93036,
                        "lbt": 93036,
                        "fund": 57314573,
                        "zbc": 0,
                        "hybk": "照明设备",
                        "zttj": {"days": 2, "ct": 2},
                    }
                ]
            },
        }

        rows = normalize_limit_up_pool_rows("2026-06-30", payload)

        self.assertEqual(rows[0]["code"], "002638")
        self.assertEqual(rows[0]["latest_price"], 4.42)
        self.assertEqual(rows[0]["first_limit_time"], "093036")
        self.assertEqual(rows[0]["consecutive_boards"], 2)
        self.assertEqual(rows[0]["limit_up_stat"], "2/2")


class LimitRiskPoolCsvRowsTest(unittest.TestCase):
    def test_normalizes_limit_down_pool_rows(self):
        payload = {
            "rc": 0,
            "data": {
                "pool": [
                    {
                        "c": "603262",
                        "m": 1,
                        "n": "技源集团",
                        "p": 24620,
                        "zdp": -10.01,
                        "amount": 185406897,
                        "ltsz": 984996960.0,
                        "tshare": 9848246200.0,
                        "pe": 107.38,
                        "hs": 18.21,
                        "fund": 1493276,
                        "lbt": 145459,
                        "fba": 28443485,
                        "days": 2,
                        "oc": 4,
                        "hybk": "食品加工",
                    }
                ]
            },
        }

        rows = normalize_limit_down_pool_rows("2026-06-30", payload)

        self.assertEqual(rows[0]["code"], "603262")
        self.assertEqual(rows[0]["latest_price"], 24.62)
        self.assertEqual(rows[0]["last_limit_time"], "145459")
        self.assertEqual(rows[0]["consecutive_limit_down_days"], 2)
        self.assertEqual(rows[0]["open_board_count"], 4)

    def test_normalizes_failed_limit_up_pool_rows(self):
        payload = {
            "rc": 0,
            "data": {
                "pool": [
                    {
                        "c": "002212",
                        "m": 0,
                        "n": "天融信",
                        "p": 5980,
                        "ztp": 6140,
                        "zdp": 7.16,
                        "amount": 587697824,
                        "ltsz": 6977726719.34,
                        "tshare": 7053134154.56,
                        "hs": 8.31,
                        "fbt": 93227,
                        "zbc": 6,
                        "zf": 9.67,
                        "zs": 0.0,
                        "zttj": {"days": 0, "ct": 0},
                        "hybk": "软件开发",
                    }
                ]
            },
        }

        rows = normalize_failed_limit_up_pool_rows("2026-06-30", payload)

        self.assertEqual(rows[0]["code"], "002212")
        self.assertEqual(rows[0]["latest_price"], 5.98)
        self.assertEqual(rows[0]["limit_up_price"], 6.14)
        self.assertEqual(rows[0]["first_limit_time"], "093227")
        self.assertEqual(rows[0]["failed_open_count"], 6)
        self.assertEqual(rows[0]["limit_up_stat"], "0/0")


class PreviousLimitFeedbackCsvRowsTest(unittest.TestCase):
    def test_normalizes_previous_limit_feedback_rows(self):
        previous_limit_payload = {
            "rc": 0,
            "data": {
                "pool": [
                    {
                        "c": "002638",
                        "m": 0,
                        "n": "勤上股份",
                        "lbc": 3,
                        "fbt": 93036,
                        "lbt": 145700,
                        "fund": 57314573,
                        "zbc": 0,
                        "hybk": "照明设备",
                    },
                    {
                        "c": "600001",
                        "m": 1,
                        "n": "样本A",
                        "lbc": 1,
                        "fbt": 100101,
                        "lbt": 100101,
                        "fund": 1000000,
                        "zbc": 1,
                        "hybk": "样本行业",
                    },
                ]
            },
        }
        all_a_snapshot_payload = {
            "rows": [
                {
                    "f12": "002638",
                    "f14": "勤上股份",
                    "f2": 4.02,
                    "f3": -6.0,
                    "f4": -0.26,
                    "f6": 94783219,
                    "f8": 1.59,
                    "f15": 4.42,
                    "f16": 3.98,
                    "f17": 4.4,
                    "f18": 4.28,
                    "f20": 6349747035.84,
                    "f21": 5978845639.78,
                },
                {
                    "f12": "600001",
                    "f14": "样本A",
                    "f2": 11.0,
                    "f3": 10.0,
                    "f4": 1.0,
                    "f6": 10000000,
                    "f8": 2.0,
                    "f15": 11.0,
                    "f16": 10.0,
                    "f17": 10.2,
                    "f18": 10.0,
                    "f20": 2000000000,
                    "f21": 1000000000,
                },
            ]
        }
        today_limit_payload = {"rc": 0, "data": {"pool": [{"c": "600001", "n": "样本A"}]}}

        rows = normalize_previous_limit_feedback_rows(
            "2026-06-30",
            "2026-06-29",
            previous_limit_payload,
            all_a_snapshot_payload,
            today_limit_payload,
        )

        self.assertEqual(rows[0]["code"], "002638")
        self.assertEqual(rows[0]["previous_consecutive_boards"], 3)
        self.assertEqual(rows[0]["current_change_pct"], -6.0)
        self.assertTrue(rows[0]["is_high_board_negative"])
        self.assertEqual(rows[0]["feedback_status"], "high_board_negative")
        self.assertTrue(rows[1]["is_promoted"])
        self.assertEqual(rows[1]["feedback_status"], "promoted")


class MarketBreadthSnapshotCsvRowsTest(unittest.TestCase):
    def test_normalizes_market_breadth_snapshot_rows_and_summary(self):
        payload = {
            "rows": [
                {
                    "f12": "000001",
                    "f14": "平安银行",
                    "f2": 12.3,
                    "f3": 1.2,
                    "f4": 0.15,
                    "f5": 1000,
                    "f6": 1200000,
                    "f8": 0.8,
                    "f15": 12.5,
                    "f16": 12.0,
                    "f17": 12.1,
                    "f18": 12.15,
                    "f20": 200000000000,
                    "f21": 180000000000,
                },
                {
                    "f12": "300001",
                    "f14": "创业样本",
                    "f2": 20.0,
                    "f3": -2.5,
                    "f4": -0.5,
                    "f5": 2000,
                    "f6": 4000000,
                    "f8": 3.2,
                    "f15": 21.0,
                    "f16": 19.8,
                    "f17": 20.5,
                    "f18": 20.5,
                    "f20": 10000000000,
                    "f21": 8000000000,
                },
                {"f12": "600001", "f14": "ST样本", "f3": 0.0, "f6": 0},
            ]
        }

        rows = normalize_market_breadth_snapshot_rows("2026-06-30", payload)
        summary = summarize_market_breadth_snapshot(rows)

        self.assertEqual(rows[0]["code"], "000001")
        self.assertEqual(rows[0]["market_segment"], "main_board_sz")
        self.assertTrue(rows[0]["is_main_board_10cm"])
        self.assertEqual(rows[0]["breadth_status"], "up")
        self.assertEqual(rows[1]["market_segment"], "chinext")
        self.assertFalse(rows[1]["is_main_board_10cm"])
        self.assertTrue(rows[2]["is_st_or_delisting"])
        self.assertEqual(summary["row_count"], 3)
        self.assertEqual(summary["advancers"], 1)
        self.assertEqual(summary["decliners"], 1)
        self.assertEqual(summary["flat_count"], 1)
        self.assertEqual(summary["main_board_10cm_count"], 1)

    def test_parses_tencent_quote_text(self):
        values = [""] * 53
        values[1] = "平安银行"
        values[2] = "000001"
        values[3] = "10.05"
        values[4] = "10.24"
        values[5] = "10.20"
        values[6] = "1111353"
        values[31] = "-0.19"
        values[32] = "-1.86"
        values[33] = "10.30"
        values[34] = "10.00"
        values[37] = "112120"
        values[38] = "1.95"
        values[44] = "1950.29"
        values[45] = "1800.00"
        text = 'v_sz000001="' + "~".join(values) + '";'

        rows = parse_tencent_quote_text(text)

        self.assertEqual(rows[0]["f12"], "000001")
        self.assertEqual(rows[0]["f14"], "平安银行")
        self.assertEqual(rows[0]["f2"], 10.05)
        self.assertEqual(rows[0]["f3"], -1.86)
        self.assertEqual(rows[0]["f6"], 1121200000)
        self.assertEqual(rows[0]["f20"], 195029000000.0)


class IndexTurnoverSnapshotCsvRowsTest(unittest.TestCase):
    def test_parses_and_summarizes_tencent_index_quote_text(self):
        values = [""] * 88
        values[1] = "上证指数"
        values[2] = "000001"
        values[3] = "4094.40"
        values[4] = "4073.90"
        values[5] = "4058.17"
        values[30] = "20260630160219"
        values[31] = "20.50"
        values[32] = "0.50"
        values[33] = "4097.42"
        values[34] = "4052.17"
        values[36] = "598412203"
        values[37] = "153032596"
        text = 'v_sh000001="' + "~".join(values) + '";'

        payload = {"rows": parse_tencent_index_quote_text(text), "source": "tencent_index_quote"}
        rows = normalize_index_turnover_snapshot_rows("2026-06-30", payload)
        summary = summarize_index_turnover_snapshot(rows)

        self.assertEqual(rows[0]["index_symbol"], "sh000001")
        self.assertEqual(rows[0]["name"], "上证指数")
        self.assertEqual(rows[0]["amount_yuan"], 1530325960000)
        self.assertEqual(rows[0]["amount_yi"], 15303.26)
        self.assertEqual(summary["market_turnover_yi"], 15303.26)

    def test_extracts_standard_index_snapshot_metrics(self):
        payload = {
            "rows": [
                {
                    "index_symbol": "sh000001",
                    "amount_yuan": 1530325960000,
                    "change_pct": 0.5,
                },
                {
                    "index_symbol": "sz399001",
                    "amount_yuan": 1743431710000,
                    "change_pct": 2.48,
                },
            ]
        }

        metrics = extract_index_snapshot_metrics(payload)

        self.assertEqual(metrics["market_turnover_yi"], 32737.58)
        self.assertEqual(metrics["index_change_pct"], 0.5)
        self.assertEqual(metrics["sz_index_change_pct"], 2.48)


if __name__ == "__main__":
    unittest.main()
