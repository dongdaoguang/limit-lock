import csv
import json
import tempfile
import unittest
from pathlib import Path

from limit_lock.output_paths import market_cycle_output_dir, theme_selection_output_dir
from limit_lock.theme_selection_job import DailyThemeSelectionJob


class ThemeSelectionJobTest(unittest.TestCase):
    def test_job_writes_rank_and_decision_csvs(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            output_root = Path(temp_dir)
            market_dir = market_cycle_output_dir(output_root, "2026-07-01")
            market_dir.mkdir(parents=True)
            (market_dir / "result.json").write_text(
                json.dumps(
                    {
                        "next_context": {
                            "trade_date": "2026-07-01",
                            "allow_trade": True,
                            "market_regime": "修复",
                            "market_score": 75,
                            "attack_level": "标准出手",
                            "max_position_pct": 0.15,
                            "risk_flags": [],
                        }
                    },
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )
            (market_dir / "limit_up_pool.csv").write_text(
                "trade_date,sequence,code,market,name,latest_price,change_pct,amount_yuan,"
                "float_market_cap_yuan,total_market_cap_yuan,turnover_pct,consecutive_boards,"
                "first_limit_time,last_limit_time,seal_amount_yuan,failed_open_count,industry,"
                "limit_up_days,limit_up_count_in_period,limit_up_stat,source\n"
                "2026-07-01,1,600001,1,样本A,10,10,3000000000,10000000000,12000000000,5,2,"
                "093000,093000,300000000,0,半导体,2,2,2/2,test\n"
                "2026-07-01,2,600002,1,样本B,10,10,2500000000,9000000000,11000000000,5,1,"
                "094000,094000,250000000,0,半导体,1,1,1/1,test\n"
                "2026-07-01,3,600003,1,样本C,10,10,2200000000,8000000000,10000000000,5,1,"
                "095000,095000,220000000,0,半导体,1,1,1/1,test\n"
                "2026-07-01,4,000001,0,样本D,10,10,1800000000,7000000000,9000000000,5,1,"
                "100000,100000,180000000,0,半导体,1,1,1/1,test\n"
                "2026-07-01,5,002001,0,样本E,10,10,1500000000,6000000000,8000000000,5,1,"
                "101000,101000,150000000,0,半导体,1,1,1/1,test\n",
                encoding="utf-8",
            )
            (market_dir / "previous_limit_feedback.csv").write_text(
                "trade_date,previous_trade_date,sequence,code,market,name,previous_consecutive_boards,"
                "previous_first_limit_time,previous_last_limit_time,previous_seal_amount_yuan,"
                "previous_failed_open_count,previous_industry,current_name,current_price,current_change_pct,"
                "current_change_amount,current_open,current_high,current_low,current_previous_close,"
                "current_amount_yuan,current_turnover_pct,current_float_market_cap_yuan,"
                "current_total_market_cap_yuan,is_promoted,is_high_board,is_high_board_negative,"
                "feedback_status,source\n"
                "2026-07-01,2026-06-30,1,600001,1,样本A,1,093000,093000,1,0,半导体,"
                "样本A,11,5,0.5,10,11,10,10,100000000,5,10000000000,12000000000,True,"
                "False,False,promoted,test\n",
                encoding="utf-8",
            )

            output = DailyThemeSelectionJob().run("2026-07-01", output_root)

            theme_dir = theme_selection_output_dir(output_root, "2026-07-01")
            candidates_path = theme_dir / "theme_candidates.csv"
            trace_path = theme_dir / "theme_selection_decision_trace.csv"
            self.assertTrue(candidates_path.exists())
            self.assertTrue(trace_path.exists())
            self.assertEqual(output["result"]["selected_themes"][0]["theme_name"], "半导体")

            with candidates_path.open("r", encoding="utf-8-sig", newline="") as file:
                rows = list(csv.DictReader(file))

            self.assertEqual(rows[0]["theme_name"], "半导体")
            self.assertEqual(rows[0]["status"], "pass")


if __name__ == "__main__":
    unittest.main()
