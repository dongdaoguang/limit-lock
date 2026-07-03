import csv
import tempfile
import unittest
from pathlib import Path

from limit_lock.concept_board_cleaning import (
    classify_concept_board,
    clean_concept_board_rows,
    clean_ths_concept_board_csv,
)
from limit_lock.output_paths import ths_concept_board_output_dir


class ConceptBoardCleaningTest(unittest.TestCase):
    def test_excludes_trading_state_without_renaming_concept(self):
        row = {
            "concept_name": "ST板块",
            "company_count": "211",
            "change_pct": "2.23",
            "net_inflow_yi": "-1.95",
            "leader_name": "ST银江",
            "leader_change_pct": "13.26",
        }

        result = classify_concept_board(row)
        cleaned = clean_concept_board_rows([row])[0]

        self.assertEqual(cleaned["concept_name"], "ST板块")
        self.assertEqual(result.classification, "trading_state")
        self.assertEqual(result.keep_status, "exclude")
        self.assertTrue(result.is_noise)

    def test_keeps_industry_theme_original_name(self):
        row = {
            "concept_name": "玻璃基板",
            "company_count": "39",
            "change_pct": "4.2",
            "net_inflow_yi": "8.5",
            "leader_name": "样本股",
            "leader_change_pct": "10.1",
            "drive_event": "玻璃基板+先进封装",
        }

        cleaned = clean_concept_board_rows([row])[0]

        self.assertEqual(cleaned["concept_name"], "玻璃基板")
        self.assertEqual(cleaned["classification"], "industry_theme")
        self.assertEqual(cleaned["keep_status"], "keep")
        self.assertNotIn("standard_theme_name", cleaned)

    def test_earnings_event_is_deleted_without_renaming(self):
        row = {
            "concept_name": "2026中报预增",
            "company_count": "17",
            "change_pct": "0.8",
            "net_inflow_yi": "-14.51",
            "leader_name": "三瑞智能",
            "leader_change_pct": "14.24",
        }

        result = classify_concept_board(row)

        self.assertEqual(result.classification, "earnings_event")
        self.assertEqual(result.keep_status, "exclude")

    def test_company_concept_is_deleted(self):
        row = {
            "concept_name": "华为概念",
            "company_count": "1003",
            "change_pct": "-2.02",
            "net_inflow_yi": "-223.56",
            "leader_name": "样本股",
            "leader_change_pct": "3.0",
        }

        result = classify_concept_board(row)

        self.assertEqual(result.classification, "company_concept")
        self.assertEqual(result.keep_status, "exclude")

    def test_second_pass_pruning_categories_are_deleted(self):
        cases = [
            ("医美概念", "medical_noise"),
            ("猪肉", "weak_agri_food"),
            ("跨境电商", "weak_service_channel"),
            ("数字经济", "generic_macro_policy"),
            ("人工智能", "too_broad_old_theme"),
            ("智慧城市", "municipal_infra"),
            ("元宇宙", "old_digital_hype"),
            ("俄乌冲突概念", "oneoff_event_conflict"),
        ]

        for concept_name, expected_classification in cases:
            with self.subTest(concept_name=concept_name):
                row = {
                    "concept_name": concept_name,
                    "company_count": "45",
                    "change_pct": "4.2",
                    "net_inflow_yi": "8.5",
                    "leader_name": "样本股",
                    "leader_change_pct": "10.1",
                }

                result = classify_concept_board(row)

                self.assertEqual(result.classification, expected_classification)
                self.assertEqual(result.keep_status, "exclude")
                self.assertTrue(result.is_noise)

    def test_writes_final_and_deleted_outputs(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            output_dir = ths_concept_board_output_dir(temp_dir, "2026-07-02")
            output_dir.mkdir(parents=True)
            raw_file = output_dir / "ths_concept_boards_realtime.csv"
            fields = [
                "trade_date",
                "period",
                "rank",
                "concept_name",
                "company_count",
                "change_pct",
                "net_inflow_yi",
                "leader_name",
                "leader_change_pct",
                "drive_event",
            ]
            rows = [
                {
                    "trade_date": "2026-07-02",
                    "period": "realtime",
                    "rank": "1",
                    "concept_name": "玻璃基板",
                    "company_count": "39",
                    "change_pct": "4.2",
                    "net_inflow_yi": "8.5",
                    "leader_name": "样本股",
                    "leader_change_pct": "10.1",
                    "drive_event": "玻璃基板+先进封装",
                },
                {
                    "trade_date": "2026-07-02",
                    "period": "realtime",
                    "rank": "2",
                    "concept_name": "ST板块",
                    "company_count": "211",
                    "change_pct": "2.23",
                    "net_inflow_yi": "-1.95",
                    "leader_name": "ST银江",
                    "leader_change_pct": "13.26",
                    "drive_event": "",
                },
            ]
            with raw_file.open("w", encoding="utf-8-sig", newline="") as file:
                writer = csv.DictWriter(file, fieldnames=fields)
                writer.writeheader()
                writer.writerows(rows)

            output = clean_ths_concept_board_csv(trade_date="2026-07-02", output_root=temp_dir)

            manifest = output["manifest"]
            self.assertEqual(manifest["final_count"], 1)
            self.assertEqual(manifest["deleted_count"], 1)
            self.assertEqual(manifest["keep_count"], 1)
            self.assertTrue(Path(manifest["csv_files"]["final"]).exists())
            self.assertTrue(Path(manifest["csv_files"]["deleted"]).exists())


if __name__ == "__main__":
    unittest.main()
