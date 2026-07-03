import csv
import tempfile
import unittest
from pathlib import Path

from limit_lock.output_paths import ths_concept_board_output_dir
from limit_lock.ths_concept_boards import (
    CONCEPT_BOARD_CSV_FIELDS,
    ThsConceptBoardPackage,
    merge_concept_board_rows,
    parse_first_table,
    save_ths_concept_board_csv,
)


class ThsConceptBoardsTest(unittest.TestCase):
    def test_parses_table_text_and_href(self):
        html = """
        <table>
          <tr><th>序号</th><th>行业</th><th>涨跌幅</th><th>领涨股</th></tr>
          <tr><td>1</td><td><a href="/gn/detail/code/308001/">样本概念</a></td><td>3.50%</td><td>样本股</td></tr>
        </table>
        """

        rows = parse_first_table(html)

        self.assertEqual(rows[0]["行业"], "样本概念")
        self.assertEqual(rows[0]["行业__href"], "/gn/detail/code/308001/")
        self.assertEqual(rows[0]["涨跌幅"], "3.50%")

    def test_merges_fund_flow_and_summary_rows(self):
        fund_rows = [
            {
                "行业": "样本概念",
                "行业指数": "1100.5",
                "涨跌幅": "3.50%",
                "流入资金(亿)": "10.25",
                "流出资金(亿)": "8.20",
                "净额(亿)": "2.05",
                "公司家数": "12",
                "领涨股": "样本股",
                "涨跌幅.1": "10.00%",
                "当前价(元)": "11.23",
            }
        ]
        summary_rows = [
            {
                "日期": "2026-07-02",
                "概念名称": "样本概念",
                "概念名称__href": "http://q.10jqka.com.cn/gn/detail/code/308001/",
                "驱动事件": "样本事件",
                "龙头股": "样本股",
                "成分股数量": "12",
            }
        ]

        rows = merge_concept_board_rows(
            "2026-07-02",
            "realtime",
            fund_rows,
            summary_rows,
            ["fund-url"],
            ["summary-url"],
        )

        self.assertEqual(rows[0]["concept_name"], "样本概念")
        self.assertEqual(rows[0]["concept_code"], "308001")
        self.assertEqual(rows[0]["change_pct"], 3.5)
        self.assertEqual(rows[0]["net_inflow_yi"], 2.05)
        self.assertEqual(rows[0]["leader_change_pct"], 10.0)
        self.assertEqual(rows[0]["component_count"], 12)

    def test_saves_csv_with_expected_fields(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            output_dir = ths_concept_board_output_dir(temp_dir, "2026-07-02")
            package = ThsConceptBoardPackage(
                trade_date="2026-07-02",
                period="realtime",
                rows=[
                    {
                        "trade_date": "2026-07-02",
                        "period": "realtime",
                        "rank": 1,
                        "concept_name": "样本概念",
                        "change_pct": 3.5,
                    }
                ],
                fund_rows=[],
                summary_rows=[],
                source_urls={},
                warnings=[],
            )

            csv_file = save_ths_concept_board_csv(output_dir, package)

            self.assertTrue(Path(csv_file).exists())
            with Path(csv_file).open("r", encoding="utf-8-sig", newline="") as file:
                rows = list(csv.DictReader(file))
            self.assertEqual(rows[0]["concept_name"], "样本概念")
            self.assertEqual(rows[0]["change_pct"], "3.5")
            self.assertNotIn("concept_url", rows[0])
            self.assertNotIn("fund_source_url", rows[0])
            self.assertNotIn("summary_source_url", rows[0])

    def test_source_url_fields_are_not_exported(self):
        self.assertNotIn("concept_url", CONCEPT_BOARD_CSV_FIELDS)
        self.assertNotIn("fund_source_url", CONCEPT_BOARD_CSV_FIELDS)
        self.assertNotIn("summary_source_url", CONCEPT_BOARD_CSV_FIELDS)


if __name__ == "__main__":
    unittest.main()
