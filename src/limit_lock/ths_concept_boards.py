"""Fetch and normalize Tonghuashun concept-board performance data."""

from __future__ import annotations

import csv
import html
import importlib.util
import json
import os
import re
import shutil
import subprocess
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from html.parser import HTMLParser
from pathlib import Path
from typing import Any

from .market_cycle_job import normalize_trade_date, write_json
from .output_paths import ths_concept_board_output_dir


THS_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/90.0.4430.85 Safari/537.36"
)

PERIOD_URL_BY_NAME = {
    "realtime": "http://data.10jqka.com.cn/funds/gnzjl/field/tradezdf/order/desc/page/{page}/ajax/1/free/1/",
    "3d": "http://data.10jqka.com.cn/funds/gnzjl/board/3/field/tradezdf/order/desc/page/{page}/ajax/1/free/1/",
    "5d": "http://data.10jqka.com.cn/funds/gnzjl/board/5/field/tradezdf/order/desc/page/{page}/ajax/1/free/1/",
    "10d": "http://data.10jqka.com.cn/funds/gnzjl/board/10/field/tradezdf/order/desc/page/{page}/ajax/1/free/1/",
    "20d": "http://data.10jqka.com.cn/funds/gnzjl/board/20/field/tradezdf/order/desc/page/{page}/ajax/1/free/1/",
}

PERIOD_LABEL_BY_NAME = {
    "realtime": "即时",
    "3d": "3日排行",
    "5d": "5日排行",
    "10d": "10日排行",
    "20d": "20日排行",
}

CONCEPT_SUMMARY_URL = "http://q.10jqka.com.cn/gn/index/field/addtime/order/desc/page/{page}/ajax/1/"

CONCEPT_BOARD_CSV_FIELDS = [
    "trade_date",
    "period",
    "rank",
    "concept_name",
    "concept_code",
    "concept_index",
    "change_pct",
    "speed_pct",
    "inflow_yi",
    "outflow_yi",
    "net_inflow_yi",
    "main_net_inflow_yi",
    "main_net_volume",
    "company_count",
    "leader_name",
    "leader_change_pct",
    "leader_price",
    "event_date",
    "drive_event",
    "leader_stocks_text",
    "component_count",
    "source",
    "raw_fund_row_json",
    "raw_summary_row_json",
]


class HtmlTableParser(HTMLParser):
    """Small table parser tailored to Tonghuashun ajax table fragments."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.tables: list[list[list[dict[str, Any]]]] = []
        self._in_table = False
        self._in_row = False
        self._in_cell = False
        self._current_table: list[list[dict[str, Any]]] = []
        self._current_row: list[dict[str, Any]] = []
        self._current_cell: dict[str, Any] | None = None
        self._anchor_depth = 0
        self._current_href = ""

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attr_map = {key: value or "" for key, value in attrs}
        if tag == "table":
            self._in_table = True
            self._current_table = []
        elif self._in_table and tag == "tr":
            self._in_row = True
            self._current_row = []
        elif self._in_row and tag in {"th", "td"}:
            self._in_cell = True
            self._current_cell = {"text": "", "hrefs": []}
        elif self._in_cell and tag == "a":
            self._anchor_depth += 1
            self._current_href = attr_map.get("href", "")
            if self._current_href and self._current_cell is not None:
                self._current_cell["hrefs"].append(self._current_href)

    def handle_data(self, data: str) -> None:
        if self._in_cell and self._current_cell is not None:
            self._current_cell["text"] += data

    def handle_endtag(self, tag: str) -> None:
        if tag == "a" and self._anchor_depth:
            self._anchor_depth -= 1
            if not self._anchor_depth:
                self._current_href = ""
        elif tag in {"th", "td"} and self._in_cell:
            if self._current_cell is not None:
                self._current_cell["text"] = normalize_text(self._current_cell.get("text", ""))
                self._current_row.append(self._current_cell)
            self._current_cell = None
            self._in_cell = False
        elif tag == "tr" and self._in_row:
            if self._current_row:
                self._current_table.append(self._current_row)
            self._current_row = []
            self._in_row = False
        elif tag == "table" and self._in_table:
            if self._current_table:
                self.tables.append(self._current_table)
            self._current_table = []
            self._in_table = False


@dataclass
class ThsConceptBoardPackage:
    trade_date: str
    period: str
    rows: list[dict[str, Any]]
    fund_rows: list[dict[str, Any]]
    summary_rows: list[dict[str, Any]]
    source_urls: dict[str, list[str]]
    warnings: list[str]


class ThsHttpClient:
    """Tonghuashun HTTP client with optional hexin-v signer support."""

    def __init__(
        self,
        hexin_v: str | None = None,
        ths_js_path: str | Path | None = None,
        min_interval_seconds: float = 0.5,
        timeout: int = 15,
    ):
        provided_hexin_v = hexin_v or os.environ.get("THS_HEXIN_V") or os.environ.get("THS_COOKIE_V")
        self.hexin_v = provided_hexin_v
        self._fixed_hexin_v = bool(provided_hexin_v)
        self.ths_js_path = Path(ths_js_path) if ths_js_path else discover_ths_js_path()
        self.min_interval_seconds = min_interval_seconds
        self.timeout = timeout
        self._last_call = 0.0
        self.warnings: list[str] = []

    def get_hexin_v(self, refresh: bool = False) -> str:
        if self.hexin_v and (self._fixed_hexin_v or not refresh):
            return self.hexin_v
        generated = generate_hexin_v(self.ths_js_path)
        if generated:
            self.hexin_v = generated
            return generated
        warning = (
            "同花顺 hexin-v 生成失败：可安装/修复 node + akshare，或通过 THS_HEXIN_V "
            "环境变量/--hexin-v 传入浏览器 Cookie v 值。"
        )
        if warning not in self.warnings:
            self.warnings.append(warning)
        return ""

    def get_text(self, url: str, headers: dict[str, str] | None = None) -> str:
        wait = self.min_interval_seconds - (time.time() - self._last_call)
        if wait > 0:
            time.sleep(wait)
        request = urllib.request.Request(url, headers={"User-Agent": THS_UA, **(headers or {})})
        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as response:
                raw = response.read()
                charset = response.headers.get_content_charset() or "gbk"
        except urllib.error.HTTPError as error:
            body = error.read().decode("utf-8", errors="replace")
            raise RuntimeError(f"同花顺请求失败 HTTP {error.code}: {url} {body[:160]}") from error
        except urllib.error.URLError as error:
            raise RuntimeError(f"同花顺请求失败: {url} {error}") from error
        finally:
            self._last_call = time.time()
        return raw.decode(charset, errors="replace")

    def get_fund_page(self, period: str, page: int) -> tuple[str, str]:
        v_code = self.get_hexin_v(refresh=True)
        url = PERIOD_URL_BY_NAME[period].format(page=page)
        headers = {
            "Accept": "text/html, */*; q=0.01",
            "Accept-Language": "zh-CN,zh;q=0.9",
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "Host": "data.10jqka.com.cn",
            "Pragma": "no-cache",
            "Referer": "http://data.10jqka.com.cn/funds/gnzjl/",
            "X-Requested-With": "XMLHttpRequest",
        }
        if v_code:
            headers["hexin-v"] = v_code
        return self.get_text(url, headers=headers), url

    def get_summary_page(self, page: int) -> tuple[str, str]:
        v_code = self.get_hexin_v(refresh=True)
        url = CONCEPT_SUMMARY_URL.format(page=page)
        headers = {"Referer": "http://q.10jqka.com.cn/gn/"}
        if v_code:
            headers["Cookie"] = f"v={v_code}"
        return self.get_text(url, headers=headers), url


def fetch_ths_concept_board_package(
    trade_date: str | None = None,
    period: str = "realtime",
    include_summary: bool = True,
    client: ThsHttpClient | None = None,
    max_pages: int | None = None,
) -> ThsConceptBoardPackage:
    if period not in PERIOD_URL_BY_NAME:
        raise ValueError(f"unsupported period: {period}")
    trade_date = normalize_trade_date(trade_date)
    client = client or ThsHttpClient()

    fund_rows, fund_urls = fetch_fund_rows(client, period, max_pages=max_pages)
    summary_rows: list[dict[str, Any]] = []
    summary_urls: list[str] = []
    if include_summary:
        try:
            summary_rows, summary_urls = fetch_summary_rows(client, max_pages=max_pages)
        except RuntimeError as error:
            client.warnings.append(f"概念时间表补充数据不可用: {error}")

    rows = merge_concept_board_rows(trade_date, period, fund_rows, summary_rows, fund_urls, summary_urls)
    return ThsConceptBoardPackage(
        trade_date=trade_date,
        period=period,
        rows=rows,
        fund_rows=fund_rows,
        summary_rows=summary_rows,
        source_urls={"fund": fund_urls, "summary": summary_urls},
        warnings=client.warnings,
    )


def fetch_fund_rows(
    client: ThsHttpClient,
    period: str,
    max_pages: int | None = None,
) -> tuple[list[dict[str, Any]], list[str]]:
    first_html, first_url = client.get_fund_page(period, 1)
    page_count = extract_page_count(first_html) or 1
    if max_pages is not None:
        page_count = min(page_count, max_pages)

    rows = parse_first_table(first_html)
    urls = [first_url]
    for page in range(2, page_count + 1):
        page_html, page_url = client.get_fund_page(period, page)
        rows.extend(parse_first_table(page_html))
        urls.append(page_url)
    return [row for row in rows if row.get("行业") or row.get("板块")], urls


def fetch_summary_rows(
    client: ThsHttpClient,
    max_pages: int | None = None,
) -> tuple[list[dict[str, Any]], list[str]]:
    first_html, first_url = client.get_summary_page(1)
    page_count = extract_page_count(first_html) or 1
    if max_pages is not None:
        page_count = min(page_count, max_pages)

    rows = parse_first_table(first_html)
    urls = [first_url]
    for page in range(2, page_count + 1):
        page_html, page_url = client.get_summary_page(page)
        rows.extend(parse_first_table(page_html))
        urls.append(page_url)
    return [row for row in rows if row.get("概念名称")], urls


def merge_concept_board_rows(
    trade_date: str,
    period: str,
    fund_rows: list[dict[str, Any]],
    summary_rows: list[dict[str, Any]],
    fund_urls: list[str],
    summary_urls: list[str],
) -> list[dict[str, Any]]:
    summary_by_name = {normalize_concept_name(row.get("概念名称")): row for row in summary_rows}
    rows = []
    for rank, fund_row in enumerate(fund_rows, start=1):
        concept_name = normalize_concept_name(fund_row.get("行业") or fund_row.get("板块"))
        summary_row = summary_by_name.get(concept_name, {})
        concept_url = extract_concept_url(fund_row, "行业__href") or extract_concept_url(summary_row, "概念名称__href")
        rows.append(
            {
                "trade_date": trade_date,
                "period": period,
                "rank": rank,
                "concept_name": concept_name,
                "concept_code": extract_concept_code(concept_url),
                "concept_index": parse_number(fund_row.get("行业指数")),
                "change_pct": parse_percent(first_present(fund_row, ["涨跌幅", "行业-涨跌幅"])),
                "speed_pct": None,
                "inflow_yi": parse_number(first_present(fund_row, ["流入资金(亿)", "流入资金"])),
                "outflow_yi": parse_number(first_present(fund_row, ["流出资金(亿)", "流出资金"])),
                "net_inflow_yi": parse_number(first_present(fund_row, ["净额(亿)", "净额"])),
                "main_net_inflow_yi": parse_number(first_present(fund_row, ["净额(亿)", "净额"])),
                "main_net_volume": None,
                "company_count": parse_int(fund_row.get("公司家数")),
                "leader_name": normalize_text(fund_row.get("领涨股", "")),
                "leader_change_pct": parse_percent(first_present(fund_row, ["涨跌幅.1", "领涨股-涨跌幅"])),
                "leader_price": parse_number(first_present(fund_row, ["当前价(元)", "当前价"])),
                "event_date": normalize_text(summary_row.get("日期", "")),
                "drive_event": normalize_text(summary_row.get("驱动事件", "")),
                "leader_stocks_text": normalize_text(summary_row.get("龙头股", "")),
                "component_count": parse_int(summary_row.get("成分股数量")),
                "source": "ths_concept_fund_flow+ths_concept_summary",
                "raw_fund_row_json": json.dumps(fund_row, ensure_ascii=False, sort_keys=True),
                "raw_summary_row_json": json.dumps(summary_row, ensure_ascii=False, sort_keys=True),
            }
        )
    return rows


def save_ths_concept_board_csv(output_dir: Path, package: ThsConceptBoardPackage) -> str:
    output_dir.mkdir(parents=True, exist_ok=True)
    suffix = package.period
    path = output_dir / f"ths_concept_boards_{suffix}.csv"
    with path.open("w", encoding="utf-8-sig", newline="") as file:
        writer = csv.DictWriter(file, fieldnames=CONCEPT_BOARD_CSV_FIELDS)
        writer.writeheader()
        for row in package.rows:
            writer.writerow({field: row.get(field, "") for field in CONCEPT_BOARD_CSV_FIELDS})
    return str(path)


def write_ths_concept_board_package(
    trade_date: str | None = None,
    output_root: str | Path = "outputs",
    period: str = "realtime",
    include_summary: bool = True,
    hexin_v: str | None = None,
    ths_js_path: str | Path | None = None,
    max_pages: int | None = None,
) -> dict[str, Any]:
    client = ThsHttpClient(hexin_v=hexin_v, ths_js_path=ths_js_path)
    package = fetch_ths_concept_board_package(
        trade_date=trade_date,
        period=period,
        include_summary=include_summary,
        client=client,
        max_pages=max_pages,
    )
    output_dir = ths_concept_board_output_dir(output_root, package.trade_date)
    csv_file = save_ths_concept_board_csv(output_dir, package)
    manifest = {
        "package": "ths_concept_boards",
        "trade_date": package.trade_date,
        "period": package.period,
        "period_label": PERIOD_LABEL_BY_NAME[package.period],
        "status": "ok" if package.rows else "empty_or_unavailable",
        "row_count": len(package.rows),
        "fund_row_count": len(package.fund_rows),
        "summary_row_count": len(package.summary_rows),
        "source": "data.10jqka.com.cn/funds/gnzjl",
        "supplement_source": "q.10jqka.com.cn/gn" if include_summary else "",
        "csv_file": csv_file,
        "source_urls": package.source_urls,
        "warnings": package.warnings,
        "field_notes": {
            "main_net_inflow_yi": "映射同花顺概念资金流向表的净额(亿)。",
            "speed_pct": "当前同花顺概念资金流公开表未返回独立涨速列，保留空列便于后续补源。",
            "main_net_volume": "当前同花顺概念资金流公开表未返回独立主力净量列，保留空列便于后续补源。",
        },
        "note": ""
        if package.rows
        else "同花顺接口未返回概念板块明细；CSV 仅包含表头，不使用估算数据填充。",
    }
    manifest_file = output_dir / f"ths_concept_boards_{package.period}_manifest.json"
    write_json(manifest_file, manifest)
    return {"manifest": {**manifest, "manifest_file": str(manifest_file)}, "rows": package.rows}


def parse_first_table(text: str) -> list[dict[str, Any]]:
    parser = HtmlTableParser()
    parser.feed(text)
    if not parser.tables:
        return []
    table = parser.tables[0]
    if not table:
        return []
    headers = [cell.get("text", "") for cell in table[0]]
    rows = []
    for raw_row in table[1:]:
        if not any(cell.get("text") for cell in raw_row):
            continue
        row: dict[str, Any] = {}
        for idx, cell in enumerate(raw_row):
            key = headers[idx] if idx < len(headers) and headers[idx] else f"column_{idx + 1}"
            key = dedupe_key(row, key)
            row[key] = cell.get("text", "")
            hrefs = cell.get("hrefs") or []
            if hrefs:
                row[f"{key}__href"] = hrefs[0]
        rows.append(row)
    return rows


def extract_page_count(text: str) -> int | None:
    match = re.search(r'class=["\']page_info["\'][^>]*>\s*\d+\s*/\s*(\d+)', text)
    if not match:
        match = re.search(r'page_info[^>]*>\s*\d+\s*/\s*(\d+)', text)
    if not match:
        return None
    return int(match.group(1))


def discover_ths_js_path() -> Path | None:
    env_path = os.environ.get("THS_JS_PATH")
    if env_path and Path(env_path).exists():
        return Path(env_path)
    spec = importlib.util.find_spec("akshare")
    if spec and spec.origin:
        candidate = Path(spec.origin).parent / "data" / "ths.js"
        if candidate.exists():
            return candidate
    return None


def generate_hexin_v(ths_js_path: Path | None) -> str:
    if not ths_js_path or not ths_js_path.exists() or not shutil.which("node"):
        return ""
    js_runner = (
        "const fs=require('fs'),vm=require('vm');"
        "const s={};"
        "vm.createContext(s);"
        "vm.runInContext(fs.readFileSync(process.argv[1],'utf8'),s);"
        "process.stdout.write(s.v());"
    )
    try:
        return subprocess.check_output(
            ["node", "-e", js_runner, str(ths_js_path)],
            text=True,
            timeout=10,
        ).strip()
    except (subprocess.SubprocessError, OSError):
        return ""


def normalize_text(value: Any) -> str:
    if value is None:
        return ""
    text = html.unescape(str(value))
    return re.sub(r"\s+", " ", text).strip()


def normalize_concept_name(value: Any) -> str:
    return normalize_text(value).replace("\u3000", " ")


def parse_number(value: Any) -> float | None:
    text = normalize_text(value)
    if not text or text in {"--", "-", "nan", "None"}:
        return None
    text = text.replace(",", "").replace("%", "")
    multiplier = 1.0
    if text.endswith("万"):
        multiplier = 1e-4
        text = text[:-1]
    elif text.endswith("亿"):
        text = text[:-1]
    try:
        return round(float(text) * multiplier, 6)
    except ValueError:
        return None


def parse_percent(value: Any) -> float | None:
    return parse_number(value)


def parse_int(value: Any) -> int | None:
    number = parse_number(value)
    return int(number) if number is not None else None


def first_present(row: dict[str, Any], keys: list[str]) -> Any:
    for key in keys:
        if key in row and row.get(key) not in (None, ""):
            return row.get(key)
    return ""


def dedupe_key(row: dict[str, Any], key: str) -> str:
    if key not in row:
        return key
    index = 1
    while f"{key}.{index}" in row:
        index += 1
    return f"{key}.{index}"


def extract_concept_url(row: dict[str, Any], key: str) -> str:
    href = normalize_text(row.get(key, ""))
    if not href:
        return ""
    if href.startswith("//"):
        return "https:" + href
    if href.startswith("/"):
        return "https://q.10jqka.com.cn" + href
    return href


def extract_concept_code(url: str) -> str:
    match = re.search(r"/code/([^/]+)/", url)
    return match.group(1) if match else ""
