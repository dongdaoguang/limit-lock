"""Daily data collection and execution for the market cycle module."""

from __future__ import annotations

import json
import csv
import contextlib
import http.client
import io
import socket
import time
import urllib.error
import urllib.parse
import urllib.request
import logging
import threading
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import asdict, replace
from datetime import date, timedelta
from pathlib import Path
from typing import Any

from .market_cycle import MarketBreadthInput, MarketCycleAnalyzer, MarketCycleResult
from .output_paths import market_cycle_output_dir


EASTMONEY_UT = "7eea3edcaed734bea9cbfc24409ed989"
DEFAULT_HEADERS = {
    "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36",
    "Referer": "https://quote.eastmoney.com/",
}
TDX_SERVERS = [
    ("119.97.185.59", 7709),
    ("124.70.133.119", 7709),
    ("116.205.183.150", 7709),
    ("123.60.73.44", 7709),
    ("116.205.163.254", 7709),
    ("121.36.225.169", 7709),
    ("123.60.70.228", 7709),
    ("124.71.9.153", 7709),
    ("110.41.147.114", 7709),
    ("124.71.187.122", 7709),
]


class JsonHttpClient:
    """Small stdlib JSON client so the first workflow has no package dependency."""

    def __init__(self, min_interval_seconds: float = 1.0):
        self.min_interval_seconds = min_interval_seconds
        self._last_call = 0.0
        self._lock = threading.Lock()

    def get_json(
        self,
        url: str,
        params: dict[str, Any] | None = None,
        headers: dict[str, str] | None = None,
        timeout: int = 15,
        max_retries: int = 3,
    ) -> dict[str, Any]:
        query = urllib.parse.urlencode(params or {})
        full_url = f"{url}?{query}" if query else url
        request = urllib.request.Request(full_url, headers={**DEFAULT_HEADERS, **(headers or {})})
        last_error: Exception | None = None
        with self._lock:
            for attempt in range(1, max_retries + 1):
                wait = self.min_interval_seconds - (time.time() - self._last_call)
                if wait > 0:
                    time.sleep(wait)
                try:
                    with urllib.request.urlopen(request, timeout=timeout) as response:
                        raw = response.read().decode("utf-8", errors="replace")
                    return json.loads(raw)
                except (http.client.RemoteDisconnected, TimeoutError, urllib.error.URLError) as error:
                    last_error = error
                    if attempt >= max_retries:
                        break
                    time.sleep(attempt * 1.5)
                finally:
                    self._last_call = time.time()
        raise RuntimeError(f"GET {url} failed after {max_retries} attempts: {last_error}")


class EastmoneyMarketDataFetcher:
    """Fetch market-cycle inputs from public Eastmoney endpoints."""

    def __init__(self, client: JsonHttpClient | None = None):
        self.client = client or JsonHttpClient()

    def fetch_limit_pool(self, pool_name: str, trade_date: str) -> dict[str, Any]:
        endpoint_by_pool = {
            "limit_up": "getTopicZTPool",
            "limit_down": "getTopicDTPool",
            "failed_limit_up": "getTopicZBPool",
        }
        sort_by_pool = {
            "limit_up": "fbt:asc",
            "limit_down": "fund:asc",
            "failed_limit_up": "fbt:asc",
        }
        page_size_by_pool = {
            "limit_up": "10000",
            "limit_down": "10000",
            "failed_limit_up": "5000",
        }
        endpoint = endpoint_by_pool[pool_name]
        params = {
            "ut": EASTMONEY_UT,
            "dpt": "wz.ztzt",
            "Pageindex": "0",
            "pagesize": page_size_by_pool[pool_name],
            "sort": sort_by_pool[pool_name],
            "date": compact_date(trade_date),
            "_": str(int(time.time() * 1000)),
        }
        return self.client.get_json(f"https://push2ex.eastmoney.com/{endpoint}", params=params)

    def fetch_all_a_snapshot(self) -> dict[str, Any]:
        try:
            return self._fetch_eastmoney_all_a_snapshot()
        except RuntimeError as error:
            payload = self.fetch_tencent_all_a_snapshot()
            payload["fallback_reason"] = str(error)
            return payload

    def _fetch_eastmoney_all_a_snapshot(self) -> dict[str, Any]:
        rows: list[dict[str, Any]] = []
        total = None
        page = 1
        page_size = 200
        max_pages = 40
        while True:
            params = {
                "pn": str(page),
                "pz": str(page_size),
                "po": "1",
                "np": "1",
                "fltt": "2",
                "invt": "2",
                "fs": "m:0+t:6,m:0+t:80,m:1+t:2,m:1+t:23,m:0+t:81+s:2048",
                "fields": "f2,f3,f4,f5,f6,f8,f12,f14,f15,f16,f17,f18,f20,f21",
                "_": str(int(time.time() * 1000)),
            }
            payload = self.client.get_json("https://push2.eastmoney.com/api/qt/clist/get", params)
            data = payload.get("data") or {}
            total = data.get("total", total)
            diff = normalize_diff(data.get("diff"))
            rows.extend(diff)
            if not diff or len(rows) >= int(total or 0) or page >= max_pages:
                return {"total": total, "rows": rows, "source": "eastmoney_all_a_snapshot"}
            page += 1

    def fetch_tencent_all_a_snapshot(self) -> dict[str, Any]:
        code_rows = fetch_stock_code_name_list()
        rows: list[dict[str, Any]] = []
        code_name_by_code = {row["code"]: row["name"] for row in code_rows}
        for batch in chunk_list([row["code"] for row in code_rows], 80):
            rows.extend(fetch_tencent_quote_rows(batch, code_name_by_code))
            time.sleep(0.05)
        return {
            "total": len(rows),
            "rows": rows,
            "source": "tencent_realtime_quote_with_akshare_code_list",
            "code_list_count": len(code_rows),
        }

    def fetch_index_turnover_snapshot(self) -> dict[str, Any]:
        rows = fetch_tencent_index_quote_rows(["sh000001", "sz399001", "sz399303", "sh000300"])
        return {"rows": rows, "source": "tencent_index_quote"}

    def fetch_index_snapshot(self) -> dict[str, Any]:
        indexes = {
            "sh000001": "1.000001",
            "sz399001": "0.399001",
        }
        result = {}
        for name, secid in indexes.items():
            params = {
                "secid": secid,
                "fields": "f43,f44,f45,f46,f47,f48,f57,f58,f60,f170,f171",
                "_": str(int(time.time() * 1000)),
            }
            result[name] = self.client.get_json(
                "https://push2.eastmoney.com/api/qt/stock/get",
                params,
            )
        return result

    def fetch_index_klines(self, limit: int = 8) -> dict[str, Any]:
        indexes = {
            "sh000001": {
                "eastmoney_secid": "1.000001",
                "tencent_symbol": "sh000001",
                "baidu_code": "000001",
                "tdx_market": 1,
                "tdx_symbol": "000001",
            },
            "sz399001": {
                "eastmoney_secid": "0.399001",
                "tencent_symbol": "sz399001",
                "baidu_code": "399001",
                "tdx_market": 0,
                "tdx_symbol": "399001",
            },
        }
        result = {}
        for name, config in indexes.items():
            result[name] = self.fetch_index_kline_with_fallback(name, config, limit)
        return result

    def fetch_index_kline_with_fallback(
        self,
        index_symbol: str,
        config: dict[str, Any],
        limit: int,
    ) -> dict[str, Any]:
        fallback_errors: dict[str, str] = {}
        sources = [
            (
                "eastmoney_index_kline",
                lambda: self.fetch_eastmoney_index_kline(config["eastmoney_secid"], limit),
            ),
            (
                "tencent_index_kline",
                lambda: fetch_tencent_index_kline_payload(config["tencent_symbol"], limit),
            ),
            (
                "baidu_index_kline",
                lambda: fetch_baidu_index_kline_payload(config["baidu_code"], limit),
            ),
            (
                "tdx_index_kline",
                lambda: fetch_tdx_index_kline_payload(
                    config["tdx_market"],
                    config["tdx_symbol"],
                    limit,
                ),
            ),
        ]
        best_partial_payload: dict[str, Any] | None = None
        for source, fetch in sources:
            try:
                payload = fetch()
                rows = parse_index_rows(payload)
                if rows:
                    payload["source"] = source
                    payload["index_symbol"] = index_symbol
                    if fallback_errors:
                        payload["fallback_errors"] = fallback_errors
                    if any(row.get("amount_yuan") is not None for row in rows):
                        return payload
                    if best_partial_payload is None:
                        payload["amount_quality"] = "missing"
                        best_partial_payload = payload
                    fallback_errors[source] = "kline rows available but amount_yuan missing"
                    continue
                fallback_errors[source] = "empty kline rows"
            except Exception as error:
                fallback_errors[source] = str(error)
        if best_partial_payload is not None:
            best_partial_payload["fallback_errors"] = fallback_errors
            return best_partial_payload
        return {
            "data": None,
            "rows": [],
            "source": None,
            "index_symbol": index_symbol,
            "error": "all index kline sources failed",
            "fallback_errors": fallback_errors,
        }

    def fetch_eastmoney_index_kline(self, secid: str, limit: int) -> dict[str, Any]:
        params = {
            "secid": secid,
            "klt": "101",
            "fqt": "1",
            "lmt": str(limit),
            "fields1": "f1,f2,f3,f4,f5",
            "fields2": "f51,f52,f53,f54,f55,f56,f57,f58,f59,f60,f61",
            "_": str(int(time.time() * 1000)),
        }
        return self.client.get_json(
            "https://push2his.eastmoney.com/api/qt/stock/kline/get",
            params,
        )


class DailyMarketCycleJob:
    """Create a dated output directory, collect inputs, analyze, and persist JSON."""

    def __init__(
        self,
        fetcher: EastmoneyMarketDataFetcher | None = None,
        analyzer: MarketCycleAnalyzer | None = None,
        logger: logging.Logger | None = None,
        max_workers: int = 4,
        refresh_market_snapshot: bool = False,
    ):
        self.fetcher = fetcher or EastmoneyMarketDataFetcher()
        self.analyzer = analyzer or MarketCycleAnalyzer()
        self.logger = logger or logging.getLogger(__name__)
        self.max_workers = max(1, max_workers)
        self.refresh_market_snapshot = refresh_market_snapshot

    def run(
        self,
        trade_date: str | None = None,
        output_root: str | Path = "outputs",
        log_file: str | None = None,
    ) -> dict[str, Any]:
        job_started_at = time.monotonic()
        trade_date = normalize_trade_date(trade_date)
        output_root = Path(output_root)
        output_dir = market_cycle_output_dir(output_root, trade_date)
        output_dir.mkdir(parents=True, exist_ok=True)
        self.logger.info(
            "START market_cycle_job trade_date=%s output_dir=%s max_workers=%s",
            trade_date,
            output_dir,
            self.max_workers,
        )

        payloads = self._collect_payloads(trade_date, output_root, output_dir)
        market_input = self._run_logged_step(
            "build_market_cycle_input",
            lambda: build_market_breadth_input(trade_date, payloads),
        )
        market_input = self._run_logged_step(
            "build_market_big_cycle_input",
            lambda: enrich_market_breadth_input_with_macro_context(
                market_input,
                payloads,
                output_root,
                trade_date,
            ),
        )
        history_inputs = self._run_logged_step(
            "load_market_cycle_history_inputs",
            lambda: load_market_cycle_history_inputs(output_root, market_input.trade_date),
        )
        result = self._run_logged_step(
            "analyze_market_cycle",
            lambda: self.analyzer.analyze(market_input, history_inputs),
        )
        self.logger.info(
            "METRIC market_cycle_result score=%s bull_score=%s bear_score=%s delta_score=%s regime=%s allow_trade=%s attack_level=%s history_days=%s",
            result.score,
            result.bull_score,
            result.bear_score,
            result.delta_score,
            result.regime,
            result.allow_trade,
            result.attack_level,
            len(history_inputs),
        )

        input_path = output_dir / "input.json"
        result_path = output_dir / "result.json"
        self._run_logged_step("write_input_json", lambda: write_json(input_path, asdict(market_input)))
        self._run_logged_step("write_result_json", lambda: write_json(result_path, result.to_dict()))
        decision_trace_path = self._run_logged_step(
            "write_market_cycle_decision_trace_csv",
            lambda: save_market_cycle_decision_trace_csv(output_dir, result),
        )

        manifest = {
            "trade_date": trade_date,
            "output_dir": str(output_dir),
            "input_file": str(input_path),
            "result_file": str(result_path),
            "csv_files": {
                **payloads.get("csv_files", {}),
                "market_cycle_decision_trace": decision_trace_path,
            },
        }
        if log_file:
            manifest["log_file"] = log_file
        self._run_logged_step("write_manifest_json", lambda: write_json(output_dir / "manifest.json", manifest))
        self.logger.info(
            "DONE market_cycle_job duration=%.2fs trade_date=%s output_dir=%s",
            time.monotonic() - job_started_at,
            trade_date,
            output_dir,
        )
        return {"manifest": manifest, "input": asdict(market_input), "result": result.to_dict()}

    def _collect_payloads(self, trade_date: str, output_root: Path, output_dir: Path) -> dict[str, Any]:
        payloads: dict[str, Any] = {"csv_files": {}}

        payloads["previous_index_turnover_snapshot"] = self._run_logged_step(
            "find_local_previous_index_turnover_snapshot",
            lambda: find_local_previous_index_turnover_snapshot(output_root, trade_date),
        )
        local_previous_turnover_rows = payloads["previous_index_turnover_snapshot"].get("rows") or []
        if local_previous_turnover_rows:
            payloads["index_klines"] = {}
            self.logger.info(
                "METRIC index_klines skipped reason=local_previous_index_turnover_available file=%s",
                payloads["previous_index_turnover_snapshot"].get("file"),
            )

        self.logger.info("START collect_payloads parallel_groups=%s", 3 if local_previous_turnover_rows else 4)
        collect_started_at = time.monotonic()
        collectors = {
            "limit_risk_pools": lambda: self._collect_limit_pool_payloads(trade_date, output_dir),
            "market_breadth_snapshot": lambda: self._collect_market_breadth_payload(trade_date, output_root, output_dir),
            "index_turnover_snapshot": lambda: self._collect_index_turnover_payload(trade_date, output_dir),
        }
        if not local_previous_turnover_rows:
            collectors["index_klines"] = self._collect_index_klines_payload
        with ThreadPoolExecutor(max_workers=min(self.max_workers, len(collectors))) as executor:
            futures = {
                executor.submit(collector): group_name
                for group_name, collector in collectors.items()
            }
            for future in as_completed(futures):
                group_name = futures[future]
                group_payload = future.result()
                payloads.update({key: value for key, value in group_payload.items() if key != "csv_files"})
                payloads["csv_files"].update(group_payload.get("csv_files", {}))
                self.logger.info("DONE collect_group group=%s", group_name)

        previous_trade_date, previous_limit_payload = self._run_logged_step(
            "fetch_previous_limit_up_pool",
            lambda: fetch_previous_limit_up_payload(
                self.fetcher,
                trade_date,
                payloads["index_klines"],
            ),
        )
        payloads["previous_trade_date"] = previous_trade_date
        payloads["previous_limit_up"] = previous_limit_payload
        self.logger.info(
            "METRIC previous_trade_date inferred=%s previous_limit_up_rows=%s",
            previous_trade_date,
            len(extract_pool_rows(previous_limit_payload)),
        )
        if not (payloads["previous_index_turnover_snapshot"].get("rows") or []):
            payloads["previous_index_turnover_snapshot"] = self._run_logged_step(
                "load_previous_index_turnover_snapshot",
                lambda: load_local_index_turnover_snapshot(output_root, previous_trade_date),
            )
        previous_turnover_rows = payloads["previous_index_turnover_snapshot"].get("rows") or []
        previous_turnover_summary = summarize_index_turnover_snapshot(previous_turnover_rows)
        self.logger.info(
            "METRIC previous_index_turnover_snapshot rows=%s market_turnover_yi=%s source=%s file=%s",
            len(previous_turnover_rows),
            previous_turnover_summary.get("market_turnover_yi"),
            payloads["previous_index_turnover_snapshot"].get("source"),
            payloads["previous_index_turnover_snapshot"].get("file"),
        )
        payloads["csv_files"]["previous_limit_feedback"] = self._run_logged_step(
            "write_previous_limit_feedback_csv",
            lambda: save_previous_limit_feedback_csv(
                output_dir,
                trade_date,
                previous_trade_date or "",
                payloads["previous_limit_up"],
                payloads["all_a_snapshot"],
                payloads["limit_up"],
            ),
        )
        feedback_rows = normalize_previous_limit_feedback_rows(
            trade_date,
            previous_trade_date or "",
            payloads["previous_limit_up"],
            payloads["all_a_snapshot"],
            payloads["limit_up"],
        )
        self.logger.info(
            "METRIC previous_limit_feedback rows=%s promoted=%s high_board_negative=%s",
            len(feedback_rows),
            sum(1 for row in feedback_rows if row.get("is_promoted")),
            sum(1 for row in feedback_rows if row.get("is_high_board_negative")),
        )

        self.logger.info(
            "DONE collect_payloads duration=%.2fs csv_files=%s",
            time.monotonic() - collect_started_at,
            ",".join(sorted(payloads["csv_files"].keys())),
        )
        return payloads

    def _collect_limit_pool_payloads(self, trade_date: str, output_dir: Path) -> dict[str, Any]:
        payloads: dict[str, Any] = {"csv_files": {}}

        payloads["limit_up"] = self._run_logged_step(
            "fetch_limit_up_pool",
            lambda: self.fetcher.fetch_limit_pool("limit_up", trade_date),
        )
        payloads["csv_files"]["limit_up"] = self._run_logged_step(
            "write_limit_up_pool_csv",
            lambda: save_limit_up_pool_csv(output_dir, trade_date, payloads["limit_up"]),
        )
        self.logger.info(
            "METRIC limit_up_pool rows=%s csv=%s",
            len(normalize_limit_up_pool_rows(trade_date, payloads["limit_up"])),
            payloads["csv_files"]["limit_up"],
        )

        payloads["limit_down"] = self._run_logged_step(
            "fetch_limit_down_pool",
            lambda: self.fetcher.fetch_limit_pool("limit_down", trade_date),
        )
        payloads["csv_files"]["limit_down"] = self._run_logged_step(
            "write_limit_down_pool_csv",
            lambda: save_limit_down_pool_csv(output_dir, trade_date, payloads["limit_down"]),
        )
        self.logger.info(
            "METRIC limit_down_pool rows=%s csv=%s",
            len(normalize_limit_down_pool_rows(trade_date, payloads["limit_down"])),
            payloads["csv_files"]["limit_down"],
        )

        payloads["failed_limit_up"] = self._run_logged_step(
            "fetch_failed_limit_up_pool",
            lambda: self.fetcher.fetch_limit_pool("failed_limit_up", trade_date),
        )
        payloads["csv_files"]["failed_limit_up"] = self._run_logged_step(
            "write_failed_limit_up_pool_csv",
            lambda: save_failed_limit_up_pool_csv(output_dir, trade_date, payloads["failed_limit_up"]),
        )
        self.logger.info(
            "METRIC failed_limit_up_pool rows=%s csv=%s",
            len(normalize_failed_limit_up_pool_rows(trade_date, payloads["failed_limit_up"])),
            payloads["csv_files"]["failed_limit_up"],
        )
        return payloads

    def _collect_market_breadth_payload(self, trade_date: str, output_root: Path, output_dir: Path) -> dict[str, Any]:
        if self.refresh_market_snapshot:
            local_snapshot_payload = {
                "rows": [],
                "source": "local_market_breadth_snapshot_refresh_requested",
                "file": str(output_dir / "market_breadth_snapshot.csv"),
            }
        else:
            local_snapshot_payload = self._run_logged_step(
                "load_local_market_breadth_snapshot",
                lambda: load_local_market_breadth_snapshot(output_root, trade_date),
            )
        if local_snapshot_payload.get("rows"):
            snapshot_payload = local_snapshot_payload
            csv_file = str(local_snapshot_payload.get("file"))
            self.logger.info(
                "METRIC market_breadth_snapshot cache_hit rows=%s file=%s",
                len(snapshot_payload.get("rows", [])),
                csv_file,
            )
        else:
            self.logger.info(
                "METRIC market_breadth_snapshot cache_miss reason=%s file=%s",
                local_snapshot_payload.get("source"),
                local_snapshot_payload.get("file"),
            )
            snapshot_payload = self._run_logged_step(
                "fetch_market_breadth_snapshot",
                self.fetcher.fetch_all_a_snapshot,
            )
            csv_file = self._run_logged_step(
                "write_market_breadth_snapshot_csv",
                lambda: save_market_breadth_snapshot_csv(output_dir, trade_date, snapshot_payload),
            )
        detected_limit_down_csv_file = self._run_logged_step(
            "write_limit_down_detected_from_snapshot_csv",
            lambda: save_limit_down_detected_from_snapshot_csv(output_dir, trade_date, snapshot_payload),
        )
        rows = normalize_market_breadth_snapshot_rows(trade_date, snapshot_payload)
        detected_limit_down_rows = detect_limit_down_rows_from_snapshot(
            trade_date,
            snapshot_payload.get("rows", []),
        )
        main_board_detected_rows = [
            row for row in detected_limit_down_rows if row.get("is_main_board_10cm")
        ]
        main_board_closed_rows = [
            row for row in main_board_detected_rows if row.get("is_closed_at_limit_down")
        ]
        summary = summarize_market_breadth_snapshot(rows)
        self.logger.info(
            "METRIC market_breadth_snapshot rows=%s main_board_rows=%s advancers=%s decliners=%s source=%s csv=%s",
            len(rows),
            summary.get("main_board_10cm_count"),
            summary.get("main_board_10cm_advancers"),
            summary.get("main_board_10cm_decliners"),
            snapshot_payload.get("source"),
            csv_file,
        )
        self.logger.info(
            "METRIC limit_down_detected_from_snapshot rows=%s main_board_rows=%s main_board_closed_rows=%s csv=%s",
            len(detected_limit_down_rows),
            len(main_board_detected_rows),
            len(main_board_closed_rows),
            detected_limit_down_csv_file,
        )
        return {
            "all_a_snapshot": snapshot_payload,
            "csv_files": {
                "market_breadth_snapshot": csv_file,
                "limit_down_detected_from_snapshot": detected_limit_down_csv_file,
            },
        }

    def _collect_index_klines_payload(self) -> dict[str, Any]:
        payload = self._run_logged_step("fetch_index_klines", self.fetcher.fetch_index_klines)
        errors = {
            symbol: item.get("error")
            for symbol, item in payload.items()
            if isinstance(item, dict) and item.get("error")
        }
        fallback_errors = {
            symbol: item.get("fallback_errors")
            for symbol, item in payload.items()
            if isinstance(item, dict) and item.get("fallback_errors") and not item.get("error")
        }
        sources = {
            symbol: item.get("source")
            for symbol, item in payload.items()
            if isinstance(item, dict)
        }
        amount_quality = {
            symbol: item.get("amount_quality", "available")
            for symbol, item in payload.items()
            if isinstance(item, dict)
        }
        if errors:
            self.logger.warning("METRIC index_klines errors=%s", errors)
        elif fallback_errors:
            self.logger.warning("METRIC index_klines fallback_used sources=%s errors=%s", sources, fallback_errors)
        else:
            self.logger.info("METRIC index_klines sources=%s amount_quality=%s", sources, amount_quality)
        return {"index_klines": payload}

    def _collect_index_turnover_payload(self, trade_date: str, output_dir: Path) -> dict[str, Any]:
        payload = self._run_logged_step(
            "fetch_index_turnover_snapshot",
            self.fetcher.fetch_index_turnover_snapshot,
        )
        csv_file = self._run_logged_step(
            "write_index_turnover_snapshot_csv",
            lambda: save_index_turnover_snapshot_csv(output_dir, trade_date, payload),
        )
        rows = normalize_index_turnover_snapshot_rows(trade_date, payload)
        summary = summarize_index_turnover_snapshot(rows)
        self.logger.info(
            "METRIC index_turnover_snapshot rows=%s market_turnover_yi=%s sh_change_pct=%s sz_change_pct=%s csv=%s",
            len(rows),
            summary.get("market_turnover_yi"),
            summary.get("sh_index_change_pct"),
            summary.get("sz_index_change_pct"),
            csv_file,
        )
        return {
            "index_turnover_snapshot": payload,
            "index_snapshot": payload,
            "csv_files": {"index_turnover_snapshot": csv_file},
        }

    def _run_logged_step(self, step_name: str, action):
        started_at = time.monotonic()
        self.logger.info("START %s", step_name)
        try:
            result = action()
        except Exception:
            self.logger.exception("FAIL %s duration=%.2fs", step_name, time.monotonic() - started_at)
            raise
        self.logger.info("DONE %s duration=%.2fs", step_name, time.monotonic() - started_at)
        return result


def build_market_breadth_input(
    requested_trade_date: str, payloads: dict[str, Any]
) -> MarketBreadthInput:
    snapshot_rows = filter_main_board_rows(payloads["all_a_snapshot"].get("rows", []))
    snapshot_by_code = {str(row.get("f12", "")): row for row in snapshot_rows}
    limit_up_rows = filter_main_board_pool_rows(extract_pool_rows(payloads["limit_up"]))
    limit_down_pool_rows = filter_main_board_pool_rows(extract_pool_rows(payloads["limit_down"]))
    detected_limit_down_rows = filter_main_board_pool_rows(
        detect_limit_down_rows_from_snapshot(requested_trade_date, snapshot_rows)
    )
    detected_limit_down_closed_rows = [
        row for row in detected_limit_down_rows if row.get("is_closed_at_limit_down")
    ]
    limit_down_rows = merge_limit_down_rows(limit_down_pool_rows, detected_limit_down_closed_rows)
    failed_limit_up_rows = filter_main_board_pool_rows(
        extract_pool_rows(payloads["failed_limit_up"])
    )
    previous_limit_up_rows = filter_main_board_pool_rows(
        extract_pool_rows(payloads.get("previous_limit_up", {}))
    )

    if not limit_up_rows:
        limit_up_rows = estimate_limit_up_rows(snapshot_rows)
    if not limit_down_rows:
        limit_down_rows = estimate_limit_down_rows(snapshot_rows)
    if not failed_limit_up_rows:
        failed_limit_up_rows = estimate_failed_limit_up_rows(snapshot_rows)

    index_metrics = extract_index_metrics(
        payloads["index_klines"],
        requested_trade_date,
        payloads.get("index_snapshot", {}),
        payloads.get("previous_index_turnover_snapshot", {}),
    )
    previous_codes = {extract_code(row) for row in previous_limit_up_rows if extract_code(row)}
    today_limit_up_codes = {extract_code(row) for row in limit_up_rows if extract_code(row)}
    previous_premiums = [
        to_float(snapshot_by_code[code].get("f3"))
        for code in previous_codes
        if code in snapshot_by_code and to_float(snapshot_by_code[code].get("f3")) is not None
    ]

    promotion_rate_pct = None
    if previous_codes:
        promotion_rate_pct = round(len(previous_codes.intersection(today_limit_up_codes)) / len(previous_codes) * 100, 2)

    high_board_negative_count = count_high_board_negative(previous_limit_up_rows, snapshot_by_code)
    avg_next_day_premium_pct = None
    if previous_premiums:
        avg_next_day_premium_pct = round(sum(previous_premiums) / len(previous_premiums), 2)

    advancers = sum(1 for row in snapshot_rows if (to_float(row.get("f3")) or 0) > 0)
    decliners = sum(1 for row in snapshot_rows if (to_float(row.get("f3")) or 0) < 0)
    highest_boards = max([extract_consecutive_boards(row) for row in limit_up_rows] or [0])

    return MarketBreadthInput(
        trade_date=index_metrics.get("actual_trade_date") or requested_trade_date,
        limit_up_count=len(limit_up_rows),
        limit_down_count=len(limit_down_rows),
        failed_limit_up_count=len(failed_limit_up_rows),
        highest_consecutive_boards=highest_boards,
        avg_next_day_premium_pct=avg_next_day_premium_pct,
        promotion_rate_pct=promotion_rate_pct,
        advancers=advancers,
        decliners=decliners,
        market_turnover_yi=index_metrics.get("market_turnover_yi"),
        previous_market_turnover_yi=index_metrics.get("previous_market_turnover_yi"),
        index_change_pct=index_metrics.get("index_change_pct"),
        high_board_negative_count=high_board_negative_count,
        metadata={
            "requested_trade_date": requested_trade_date,
            "previous_trade_date": payloads.get("previous_trade_date"),
            "universe": "main_board_10cm_ex_st",
            "source": "eastmoney_public_endpoints",
            "snapshot_main_board_count": len(snapshot_rows),
            "previous_limit_up_count": len(previous_limit_up_rows),
            "limit_down_pool_count": len(limit_down_pool_rows),
            "limit_down_detected_from_snapshot_count": len(detected_limit_down_rows),
            "limit_down_detected_closed_count": len(detected_limit_down_closed_rows),
            "limit_down_merged_count": len(limit_down_rows),
            "data_quality": build_data_quality(
                requested_trade_date,
                index_metrics.get("actual_trade_date"),
                payloads,
                previous_premiums,
            ),
            "previous_market_turnover_source": index_metrics.get("previous_market_turnover_source"),
        },
    )


def enrich_market_breadth_input_with_macro_context(
    market_input: MarketBreadthInput,
    payloads: dict[str, Any],
    output_root: str | Path,
    requested_trade_date: str,
) -> MarketBreadthInput:
    current_rows = normalize_market_breadth_snapshot_rows(
        requested_trade_date,
        payloads.get("all_a_snapshot", {}),
    )
    tradable_rows = filter_macro_tradable_rows(current_rows)
    total_count = len(tradable_rows)
    change_values = [
        to_float(row.get("change_pct"))
        for row in tradable_rows
        if to_float(row.get("change_pct")) is not None
    ]
    up_count = sum(1 for value in change_values if value and value > 0)
    down_count = sum(1 for value in change_values if value and value < 0)
    median_return = median_float(change_values)
    above_ma20_count, ma20_sample_count = count_above_ma20_from_snapshots(
        output_root,
        requested_trade_date,
        tradable_rows,
    )
    macro_index_closes = extract_macro_index_closes(payloads.get("index_snapshot", {}))
    metadata = {
        **market_input.metadata,
        "macro_total_count": total_count,
        "macro_ma20_sample_count": ma20_sample_count,
        "macro_ma20_available": above_ma20_count is not None,
        "macro_style_indexes_available": all(
            macro_index_closes.get(key) is not None for key in ("gz2000_close", "hs300_close")
        ),
    }
    return replace(
        market_input,
        macro_total_count=total_count,
        macro_above_ma20_count=above_ma20_count,
        macro_median_return_pct=median_return,
        macro_up_count=up_count,
        macro_down_count=down_count,
        macro_gz2000_close=macro_index_closes.get("gz2000_close"),
        macro_hs300_close=macro_index_closes.get("hs300_close"),
        metadata=metadata,
    )


def filter_macro_tradable_rows(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [
        row
        for row in rows
        if row.get("market_segment") != "beijing_exchange"
        and not is_truthy(row.get("is_st_or_delisting"))
        and to_float(row.get("latest_price")) is not None
        and to_float(row.get("change_pct")) is not None
    ]


def is_truthy(value: Any) -> bool:
    if isinstance(value, bool):
        return value
    if value is None:
        return False
    return str(value).strip().lower() in {"1", "true", "yes", "y"}


def median_float(values: list[float | None]) -> float | None:
    known = sorted(value for value in values if value is not None)
    if not known:
        return None
    middle = len(known) // 2
    if len(known) % 2:
        return round(known[middle], 4)
    return round((known[middle - 1] + known[middle]) / 2, 4)


def count_above_ma20_from_snapshots(
    output_root: str | Path,
    trade_date: str,
    current_rows: list[dict[str, Any]],
) -> tuple[int | None, int]:
    history_rows_by_date = load_recent_market_breadth_snapshot_rows(output_root, trade_date, 19)
    close_history: dict[str, list[float]] = {}
    for _, rows in history_rows_by_date:
        for row in filter_macro_tradable_rows(rows):
            code = str(row.get("code", ""))
            close = to_float(row.get("latest_price"))
            if code and close is not None:
                close_history.setdefault(code, []).append(close)

    above_count = 0
    sample_count = 0
    for row in current_rows:
        code = str(row.get("code", ""))
        close = to_float(row.get("latest_price"))
        if not code or close is None:
            continue
        closes = [*close_history.get(code, []), close]
        if len(closes) < 20:
            continue
        ma20 = sum(closes[-20:]) / 20
        sample_count += 1
        if close > ma20:
            above_count += 1
    if sample_count == 0:
        return None, 0
    return above_count, sample_count


def load_recent_market_breadth_snapshot_rows(
    output_root: str | Path,
    trade_date: str,
    limit: int,
) -> list[tuple[str, list[dict[str, Any]]]]:
    root = Path(output_root)
    if not root.exists():
        return []
    current_compact_date = compact_date(trade_date)
    snapshot_paths = []
    for child in root.iterdir():
        if not child.is_dir():
            continue
        date_name = child.name
        if not (date_name.isdigit() and len(date_name) == 8):
            continue
        if date_name >= current_compact_date:
            continue
        path = child / "1_market_cycle" / "market_breadth_snapshot.csv"
        if path.exists():
            snapshot_paths.append((date_name, path))
    result = []
    for date_name, path in sorted(snapshot_paths)[-limit:]:
        try:
            with path.open(encoding="utf-8-sig", newline="") as file:
                rows = list(csv.DictReader(file))
            result.append((date_name, rows))
        except OSError:
            continue
    return result


def extract_macro_index_closes(index_snapshot: dict[str, Any]) -> dict[str, float | None]:
    rows = index_snapshot.get("rows") or []
    by_symbol = {row.get("index_symbol"): row for row in rows}
    return {
        "gz2000_close": to_float(by_symbol.get("sz399303", {}).get("latest_price")),
        "hs300_close": to_float(by_symbol.get("sh000300", {}).get("latest_price")),
    }


def load_market_cycle_history_inputs(
    output_root: str | Path,
    trade_date: str,
    limit: int = 60,
) -> list[MarketBreadthInput]:
    root = Path(output_root)
    if not root.exists():
        return []
    current_compact_date = compact_date(trade_date)
    history_paths = []
    for child in root.iterdir():
        if not child.is_dir():
            continue
        date_name = child.name
        if not (date_name.isdigit() and len(date_name) == 8):
            continue
        if date_name >= current_compact_date:
            continue
        input_path = child / "1_market_cycle" / "input.json"
        if input_path.exists():
            history_paths.append((date_name, input_path))
    inputs = []
    for _, input_path in sorted(history_paths)[-limit:]:
        try:
            payload = json.loads(input_path.read_text(encoding="utf-8"))
            inputs.append(market_breadth_input_from_dict(payload))
        except (OSError, TypeError, ValueError, json.JSONDecodeError):
            continue
    return inputs


def market_breadth_input_from_dict(payload: dict[str, Any]) -> MarketBreadthInput:
    fields = MarketBreadthInput.__dataclass_fields__
    values = {key: payload[key] for key in fields if key in payload}
    return MarketBreadthInput(**values)


def build_data_quality(
    requested_trade_date: str,
    actual_trade_date: str | None,
    payloads: dict[str, Any],
    previous_premiums: list[float],
) -> dict[str, Any]:
    limit_pool_rows = len(extract_pool_rows(payloads.get("limit_up", {})))
    limit_down_pool_rows = len(extract_pool_rows(payloads.get("limit_down", {})))
    failed_limit_pool_rows = len(extract_pool_rows(payloads.get("failed_limit_up", {})))
    detected_limit_down_rows = detect_limit_down_rows_from_snapshot(
        requested_trade_date,
        payloads.get("all_a_snapshot", {}).get("rows", []),
    )
    detected_limit_down_closed_rows = [
        row for row in detected_limit_down_rows if row.get("is_closed_at_limit_down")
    ]
    previous_index_turnover_rows = len(
        (payloads.get("previous_index_turnover_snapshot", {}) or {}).get("rows") or []
    )
    return {
        "date_matches_request": actual_trade_date in {None, requested_trade_date},
        "limit_pool_available": limit_pool_rows > 0,
        "failed_limit_pool_available": failed_limit_pool_rows > 0,
        "snapshot_fallback_used": limit_pool_rows == 0 or failed_limit_pool_rows == 0,
        "limit_pool_rows": limit_pool_rows,
        "limit_down_pool_rows": limit_down_pool_rows,
        "detected_limit_down_rows": len(detected_limit_down_rows),
        "detected_limit_down_closed_rows": len(detected_limit_down_closed_rows),
        "failed_limit_pool_rows": failed_limit_pool_rows,
        "all_a_snapshot_rows": len(payloads.get("all_a_snapshot", {}).get("rows", [])),
        "previous_premium_sample_size": len(previous_premiums),
        "previous_index_turnover_local_available": previous_index_turnover_rows > 0,
        "previous_index_turnover_rows": previous_index_turnover_rows,
    }


def normalize_trade_date(value: str | None) -> str:
    if value:
        compact = value.replace("-", "")
        return f"{compact[:4]}-{compact[4:6]}-{compact[6:8]}"
    return date.today().strftime("%Y-%m-%d")


def compact_date(value: str) -> str:
    return value.replace("-", "")


def normalize_diff(diff: Any) -> list[dict[str, Any]]:
    if isinstance(diff, dict):
        return [row for row in diff.values() if isinstance(row, dict)]
    if isinstance(diff, list):
        return [row for row in diff if isinstance(row, dict)]
    return []


def extract_pool_rows(payload: dict[str, Any]) -> list[dict[str, Any]]:
    data = payload.get("data") or payload
    rows = data.get("pool") or data.get("diff") or []
    return normalize_diff(rows)


def filter_main_board_rows(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [
        row
        for row in rows
        if is_main_board_10cm(extract_code(row), extract_name(row))
        and to_float(row.get("f3")) is not None
    ]


def filter_main_board_pool_rows(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [row for row in rows if is_main_board_10cm(extract_code(row), extract_name(row))]


def is_main_board_10cm(code: str, name: str) -> bool:
    if not code or len(code) != 6:
        return False
    if is_st_or_delisting(name):
        return False
    return code.startswith(("00", "001", "002", "003", "600", "601", "603", "605"))


def is_st_or_delisting(name: str) -> bool:
    upper_name = name.upper()
    return "ST" in upper_name or "PT" in upper_name or "退" in name


def classify_market_segment(code: str) -> str:
    if code.startswith(("600", "601", "603", "605")):
        return "main_board_sh"
    if code.startswith(("000", "001", "002", "003")):
        return "main_board_sz"
    if code.startswith(("300", "301")):
        return "chinext"
    if code.startswith(("688", "689")):
        return "star_market"
    if code.startswith(("8", "4", "920")):
        return "beijing_exchange"
    return "other"


def fetch_stock_code_name_list() -> list[dict[str, str]]:
    try:
        import akshare as ak
    except ImportError as error:
        raise RuntimeError("akshare is required for the Tencent snapshot fallback") from error

    with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
        dataframe = ak.stock_info_a_code_name()

    rows = []
    for item in dataframe.to_dict("records"):
        code = str(item.get("code", "")).zfill(6)[-6:]
        name = str(item.get("name", ""))
        if code and len(code) == 6:
            rows.append({"code": code, "name": name})
    return rows


def fetch_tencent_quote_rows(
    codes: list[str],
    code_name_by_code: dict[str, str] | None = None,
) -> list[dict[str, Any]]:
    if not codes:
        return []
    symbols = [tencent_symbol(code) for code in codes]
    url = "https://qt.gtimg.cn/q=" + ",".join(symbols)
    request = urllib.request.Request(url, headers={"User-Agent": DEFAULT_HEADERS["User-Agent"]})
    with urllib.request.urlopen(request, timeout=15) as response:
        text = response.read().decode("gbk", errors="ignore")
    return parse_tencent_quote_text(text, code_name_by_code or {})


def parse_tencent_quote_text(
    text: str,
    code_name_by_code: dict[str, str] | None = None,
) -> list[dict[str, Any]]:
    code_name_by_code = code_name_by_code or {}
    rows = []
    for line in text.split(";"):
        if not line.strip() or '"' not in line:
            continue
        values = line.split('"', 2)[1].split("~")
        if len(values) < 49:
            continue
        code = str(values[2] or "").zfill(6)[-6:]
        if not code:
            continue
        name = values[1] or code_name_by_code.get(code, "")
        rows.append(
            {
                "f2": parse_tencent_number(values[3]),
                "f3": parse_tencent_number(values[32]),
                "f4": parse_tencent_number(values[31]),
                "f5": parse_tencent_number(values[6]),
                "f6": multiply_number(parse_tencent_number(values[37]), 10000),
                "f8": parse_tencent_number(values[38]),
                "f12": code,
                "f14": name,
                "f15": parse_tencent_number(values[33]),
                "f16": parse_tencent_number(values[34]),
                "f17": parse_tencent_number(values[5]),
                "f18": parse_tencent_number(values[4]),
                "f20": multiply_number(parse_tencent_number(values[44]), 100000000),
                "f21": multiply_number(parse_tencent_number(values[45]), 100000000),
                "_source": "tencent_realtime_quote",
            }
        )
    return rows


def fetch_tencent_index_quote_rows(index_symbols: list[str]) -> list[dict[str, Any]]:
    if not index_symbols:
        return []
    url = "https://qt.gtimg.cn/q=" + ",".join(index_symbols)
    request = urllib.request.Request(url, headers={"User-Agent": DEFAULT_HEADERS["User-Agent"]})
    with urllib.request.urlopen(request, timeout=15) as response:
        text = response.read().decode("gbk", errors="ignore")
    return parse_tencent_index_quote_text(text)


def fetch_tencent_index_kline_payload(index_symbol: str, limit: int = 8) -> dict[str, Any]:
    url = (
        "https://web.ifzq.gtimg.cn/appstock/app/fqkline/get?"
        + urllib.parse.urlencode({"param": f"{index_symbol},day,,,{limit},qfq"})
    )
    request = urllib.request.Request(url, headers={"User-Agent": DEFAULT_HEADERS["User-Agent"]})
    with urllib.request.urlopen(request, timeout=15) as response:
        payload = json.loads(response.read().decode("utf-8", errors="replace"))
    rows = parse_tencent_index_kline_rows(payload, index_symbol)
    return {"rows": rows, "source": "tencent_index_kline", "raw_code": payload.get("code")}


def parse_tencent_index_kline_rows(
    payload: dict[str, Any],
    index_symbol: str,
) -> list[dict[str, Any]]:
    data = payload.get("data") or {}
    symbol_data = data.get(index_symbol) or {}
    raw_rows = symbol_data.get("qfqday") or symbol_data.get("day") or []
    rows: list[dict[str, Any]] = []
    previous_close: float | None = None
    for item in raw_rows:
        if len(item) < 6:
            continue
        open_price = to_float(item[1])
        close_price = to_float(item[2])
        high_price = to_float(item[3])
        low_price = to_float(item[4])
        change_pct = None
        if previous_close and close_price is not None:
            change_pct = round((close_price / previous_close - 1) * 100, 2)
        rows.append(
            {
                "date": str(item[0]),
                "open": open_price,
                "close": close_price,
                "high": high_price,
                "low": low_price,
                "volume": to_float(item[5]),
                "amount_yuan": None,
                "amplitude_pct": None,
                "change_pct": change_pct,
                "source": "tencent_index_kline",
            }
        )
        if close_price is not None:
            previous_close = close_price
    return rows


def fetch_baidu_index_kline_payload(index_code: str, limit: int = 8) -> dict[str, Any]:
    params = {
        "all": "1",
        "isIndex": "true",
        "isBk": "false",
        "isBlock": "false",
        "isFutures": "false",
        "isStock": "false",
        "newFormat": "1",
        "group": "quotation_kline_ab",
        "finClientType": "pc",
        "code": index_code,
        "ktype": "1",
    }
    url = "https://finance.pae.baidu.com/selfselect/getstockquotation?" + urllib.parse.urlencode(params)
    headers = {
        "User-Agent": DEFAULT_HEADERS["User-Agent"],
        "Accept": "application/vnd.finance-web.v1+json",
        "Origin": "https://gushitong.baidu.com",
        "Referer": "https://gushitong.baidu.com/",
    }
    request = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(request, timeout=15) as response:
        payload = json.loads(response.read().decode("utf-8", errors="replace"))
    rows = parse_baidu_index_kline_rows(payload)[-limit:]
    return {"rows": rows, "source": "baidu_index_kline", "raw_result_code": payload.get("ResultCode")}


def parse_baidu_index_kline_rows(payload: dict[str, Any]) -> list[dict[str, Any]]:
    if str(payload.get("ResultCode")) != "0":
        return []
    result = payload.get("Result") or {}
    if isinstance(result, list):
        return []
    market_data = (result.get("newMarketData") or {})
    keys = [str(key) for key in market_data.get("keys") or []]
    raw_data = str(market_data.get("marketData") or "")
    rows: list[dict[str, Any]] = []
    previous_close: float | None = None
    for raw_row in raw_data.split(";"):
        if not raw_row.strip():
            continue
        values = raw_row.split(",")
        row_by_key = {
            keys[index]: values[index]
            for index in range(min(len(keys), len(values)))
        }
        close_price = first_float(row_by_key, ("close", "closePrice", "收盘"))
        change_pct = first_float(row_by_key, ("ratio", "changeRatio", "涨跌幅"))
        if change_pct is None and previous_close and close_price is not None:
            change_pct = round((close_price / previous_close - 1) * 100, 2)
        rows.append(
            {
                "date": normalize_baidu_kline_date(row_by_key.get("time") or row_by_key.get("date") or values[0]),
                "open": first_float(row_by_key, ("open", "openPrice", "开盘")),
                "close": close_price,
                "high": first_float(row_by_key, ("high", "highPrice", "最高")),
                "low": first_float(row_by_key, ("low", "lowPrice", "最低")),
                "volume": first_float(row_by_key, ("volume", "成交量")),
                "amount_yuan": first_float(row_by_key, ("amount", "成交额")),
                "amplitude_pct": first_float(row_by_key, ("amplitude", "振幅")),
                "change_pct": change_pct,
                "source": "baidu_index_kline",
            }
        )
        if close_price is not None:
            previous_close = close_price
    return rows


def fetch_tdx_index_kline_payload(
    market: int,
    symbol: str,
    limit: int = 8,
) -> dict[str, Any]:
    client = create_tdx_client()
    try:
        dataframe = client.bars(symbol=symbol, market=market, category=4, offset=limit)
    except TypeError:
        dataframe = client.bars(symbol=symbol, category=4, offset=limit)
    rows = parse_tdx_index_kline_rows(dataframe)
    return {"rows": rows[-limit:], "source": "tdx_index_kline"}


def create_tdx_client():
    try:
        from mootdx.quotes import Quotes
    except ImportError as error:
        raise RuntimeError("mootdx is not installed") from error

    for ip, port in TDX_SERVERS:
        if probe_socket(ip, port):
            return Quotes.factory(market="std", server=(ip, port))
    try:
        return Quotes.factory(market="std", bestip=True)
    except Exception:
        pass
    return Quotes.factory(market="std")


def probe_socket(ip: str, port: int, timeout: float = 2.0) -> bool:
    try:
        with socket.create_connection((ip, port), timeout=timeout):
            return True
    except OSError:
        return False


def parse_tdx_index_kline_rows(dataframe: Any) -> list[dict[str, Any]]:
    if dataframe is None:
        return []
    records = dataframe.to_dict("records") if hasattr(dataframe, "to_dict") else list(dataframe)
    rows: list[dict[str, Any]] = []
    previous_close: float | None = None
    for item in records:
        trade_date = normalize_baidu_kline_date(item.get("datetime") or item.get("date"))
        close_price = to_float(item.get("close"))
        change_pct = None
        if previous_close and close_price is not None:
            change_pct = round((close_price / previous_close - 1) * 100, 2)
        rows.append(
            {
                "date": trade_date,
                "open": to_float(item.get("open")),
                "close": close_price,
                "high": to_float(item.get("high")),
                "low": to_float(item.get("low")),
                "volume": to_float(item.get("vol") if item.get("vol") is not None else item.get("volume")),
                "amount_yuan": to_float(item.get("amount")),
                "amplitude_pct": None,
                "change_pct": change_pct,
                "source": "tdx_index_kline",
            }
        )
        if close_price is not None:
            previous_close = close_price
    return rows


def first_float(row: dict[str, Any], keys: tuple[str, ...]) -> float | None:
    for key in keys:
        if key in row:
            value = to_float(row.get(key))
            if value is not None:
                return value
    return None


def normalize_baidu_kline_date(value: Any) -> str:
    text = str(value or "")
    if len(text) >= 10 and text[4] == "-" and text[7] == "-":
        return text[:10]
    digits = "".join(char for char in text if char.isdigit())
    if len(digits) >= 8:
        return f"{digits[:4]}-{digits[4:6]}-{digits[6:8]}"
    return text


def parse_tencent_index_quote_text(text: str) -> list[dict[str, Any]]:
    rows = []
    for line in text.split(";"):
        if not line.strip() or "=" not in line or '"' not in line:
            continue
        key = line.split("=", 1)[0].strip().replace("v_", "")
        values = line.split('"', 2)[1].split("~")
        if len(values) < 38:
            continue
        amount_yuan = multiply_number(parse_tencent_number(values[37]), 10000)
        rows.append(
            {
                "index_symbol": key,
                "index_code": str(values[2] or "").zfill(6)[-6:],
                "name": values[1],
                "latest_price": parse_tencent_number(values[3]),
                "previous_close": parse_tencent_number(values[4]),
                "open": parse_tencent_number(values[5]),
                "volume": parse_tencent_number(values[36]),
                "amount_yuan": amount_yuan,
                "amount_yi": round(amount_yuan / 1e8, 2) if amount_yuan is not None else None,
                "change_amount": parse_tencent_number(values[31]),
                "change_pct": parse_tencent_number(values[32]),
                "high": parse_tencent_number(values[33]),
                "low": parse_tencent_number(values[34]),
                "timestamp": values[30],
                "source": "tencent_index_quote",
            }
        )
    return rows


def parse_tencent_number(value: Any) -> float | None:
    if value in (None, "", "-"):
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def multiply_number(value: float | None, multiplier: float) -> float | None:
    if value is None:
        return None
    return value * multiplier


def tencent_symbol(code: str) -> str:
    if code.startswith(("8", "4", "920")):
        return f"bj{code}"
    if code.startswith(("6", "9")):
        return f"sh{code}"
    return f"sz{code}"


def chunk_list(items: list[str], size: int) -> list[list[str]]:
    return [items[index : index + size] for index in range(0, len(items), size)]


def extract_code(row: dict[str, Any]) -> str:
    for key in ("c", "code", "f12", "SECURITY_CODE"):
        value = row.get(key)
        if value is not None:
            return str(value).zfill(6)[-6:]
    return ""


def extract_name(row: dict[str, Any]) -> str:
    for key in ("n", "name", "f14", "SECURITY_NAME_ABBR"):
        value = row.get(key)
        if value is not None:
            return str(value)
    return ""


def estimate_limit_up_rows(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [row for row in rows if (to_float(row.get("f3")) or 0) >= 9.8]


def estimate_limit_down_rows(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [row for row in rows if (to_float(row.get("f3")) or 0) <= -9.8]


def detect_limit_down_rows_from_snapshot(
    trade_date: str,
    snapshot_rows: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for item in snapshot_rows:
        code = extract_code(item)
        name = extract_name(item)
        latest_price = to_float(item.get("f2"))
        low = to_float(item.get("f16"))
        previous_close = to_float(item.get("f18"))
        limit_down_pct = infer_limit_down_pct(code, name)
        if (
            not code
            or latest_price is None
            or low is None
            or previous_close is None
            or latest_price <= 0
            or low <= 0
            or previous_close <= 0
            or limit_down_pct is None
        ):
            continue
        limit_down_price = round(previous_close * (1 - limit_down_pct / 100), 2)
        is_closed_at_limit_down = latest_price <= limit_down_price + 0.01
        is_touched_limit_down = low <= limit_down_price + 0.01
        if not is_touched_limit_down:
            continue
        rows.append(
            {
                "trade_date": trade_date,
                "sequence": len(rows) + 1,
                "code": code,
                "name": name,
                "market_segment": classify_market_segment(code),
                "latest_price": latest_price,
                "change_pct": to_float(item.get("f3")),
                "low": low,
                "previous_close": previous_close,
                "calculated_limit_down_price": limit_down_price,
                "limit_down_pct": limit_down_pct,
                "is_closed_at_limit_down": is_closed_at_limit_down,
                "is_touched_limit_down": is_touched_limit_down,
                "amount_yuan": to_float(item.get("f6")),
                "turnover_pct": to_float(item.get("f8")),
                "float_market_cap_yuan": to_float(item.get("f21")),
                "total_market_cap_yuan": to_float(item.get("f20")),
                "is_main_board_10cm": is_main_board_10cm(code, name),
                "is_st_or_delisting": is_st_or_delisting(name),
                "detection_note": "closed_at_limit_down"
                if is_closed_at_limit_down
                else "touched_limit_down_intraday",
                "source": "snapshot_limit_down_detection",
            }
        )
    return rows


def infer_limit_down_pct(code: str, name: str) -> float | None:
    if not code or len(code) != 6:
        return None
    if is_st_or_delisting(name):
        return 5.0
    if code.startswith(("300", "301", "688", "689")):
        return 20.0
    if code.startswith(("00", "001", "002", "003", "600", "601", "603", "605")):
        return 10.0
    return None


def merge_limit_down_rows(
    pool_rows: list[dict[str, Any]],
    detected_rows: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    merged = list(pool_rows)
    existing_codes = {extract_code(row) for row in merged if extract_code(row)}
    for row in detected_rows:
        code = extract_code(row)
        if code and code not in existing_codes:
            merged.append(row)
            existing_codes.add(code)
    return merged


def estimate_failed_limit_up_rows(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    failed = []
    for row in rows:
        previous_close = to_float(row.get("f18"))
        high = to_float(row.get("f15"))
        change_pct = to_float(row.get("f3"))
        if previous_close and high and change_pct is not None:
            high_pct = (high / previous_close - 1) * 100
            if high_pct >= 9.8 and change_pct < 9.8:
                failed.append(row)
    return failed


def extract_consecutive_boards(row: dict[str, Any]) -> int:
    for key in ("lbc", "lb", "highDays", "continueBoardCount"):
        value = row.get(key)
        if value is not None:
            number = to_float(value)
            return int(number or 0)
    zttj = row.get("zttj")
    if isinstance(zttj, dict):
        for key in ("ct", "days"):
            number = to_float(zttj.get(key))
            if number is not None:
                return int(number)
    return 1 if row else 0


def infer_previous_trade_date(index_klines: dict[str, Any], requested_trade_date: str) -> str | None:
    rows = parse_index_rows(index_klines.get("sh000001", {}))
    dates = [row["date"] for row in rows if row["date"] <= requested_trade_date]
    if len(dates) >= 2:
        return dates[-2]
    if len(rows) >= 2:
        return rows[-2]["date"]
    return None


def fetch_previous_limit_up_payload(
    fetcher: EastmoneyMarketDataFetcher,
    trade_date: str,
    index_klines: dict[str, Any] | None = None,
    lookback_days: int = 10,
) -> tuple[str | None, dict[str, Any]]:
    inferred_date = infer_previous_trade_date(index_klines or {}, trade_date)
    tried_dates = set()
    if inferred_date:
        tried_dates.add(inferred_date)
        payload = fetcher.fetch_limit_pool("limit_up", inferred_date)
        if extract_pool_rows(payload):
            return inferred_date, payload

    for candidate in iter_previous_weekdays(trade_date, lookback_days):
        if candidate in tried_dates:
            continue
        payload = fetcher.fetch_limit_pool("limit_up", candidate)
        if extract_pool_rows(payload):
            return candidate, payload
    return inferred_date, {}


def iter_previous_weekdays(trade_date: str, lookback_days: int) -> list[str]:
    current = date.fromisoformat(trade_date)
    candidates = []
    for offset in range(1, lookback_days + 1):
        candidate = current - timedelta(days=offset)
        if candidate.weekday() >= 5:
            continue
        candidates.append(candidate.strftime("%Y-%m-%d"))
    return candidates


def extract_index_metrics(
    index_klines: dict[str, Any],
    requested_trade_date: str,
    index_snapshot: dict[str, Any] | None = None,
    previous_index_snapshot: dict[str, Any] | None = None,
) -> dict[str, Any]:
    sh_rows = parse_index_rows(index_klines.get("sh000001", {}))
    sz_rows = parse_index_rows(index_klines.get("sz399001", {}))
    snapshot_metrics = extract_index_snapshot_metrics(index_snapshot or {})
    if not sh_rows or not sz_rows:
        return apply_previous_index_snapshot_metrics(snapshot_metrics, previous_index_snapshot)

    sh_current_index = latest_index_at_or_before(sh_rows, requested_trade_date)
    sz_current_index = latest_index_at_or_before(sz_rows, requested_trade_date)
    if sh_current_index is None or sz_current_index is None:
        return apply_previous_index_snapshot_metrics({}, previous_index_snapshot)

    sh_current = sh_rows[sh_current_index]
    sz_current = sz_rows[sz_current_index]
    sh_previous = sh_rows[sh_current_index - 1] if sh_current_index > 0 else None
    sz_previous = sz_rows[sz_current_index - 1] if sz_current_index > 0 else None

    current_turnover = None
    sh_current_amount = sh_current.get("amount_yuan")
    sz_current_amount = sz_current.get("amount_yuan")
    if sh_current_amount is not None and sz_current_amount is not None:
        current_turnover = (sh_current_amount + sz_current_amount) / 1e8

    previous_turnover = None
    if sh_previous and sz_previous:
        sh_previous_amount = sh_previous.get("amount_yuan")
        sz_previous_amount = sz_previous.get("amount_yuan")
        if sh_previous_amount is not None and sz_previous_amount is not None:
            previous_turnover = (sh_previous_amount + sz_previous_amount) / 1e8

    metrics = {
        "actual_trade_date": sh_current["date"],
        "market_turnover_yi": round(current_turnover, 2) if current_turnover is not None else None,
        "previous_market_turnover_yi": round(previous_turnover, 2) if previous_turnover else None,
        "index_change_pct": sh_current["change_pct"],
        "sh_index_change_pct": sh_current["change_pct"],
        "sz_index_change_pct": sz_current["change_pct"],
    }
    for key, value in snapshot_metrics.items():
        if metrics.get(key) is None and value is not None:
            metrics[key] = value
    return apply_previous_index_snapshot_metrics(metrics, previous_index_snapshot)


def apply_previous_index_snapshot_metrics(
    metrics: dict[str, Any],
    previous_index_snapshot: dict[str, Any] | None = None,
) -> dict[str, Any]:
    previous_snapshot_metrics = extract_index_snapshot_metrics(previous_index_snapshot or {})
    previous_turnover = previous_snapshot_metrics.get("market_turnover_yi")
    if previous_turnover is not None:
        metrics["previous_market_turnover_yi"] = previous_turnover
        metrics["previous_market_turnover_source"] = (previous_index_snapshot or {}).get("source")
    return metrics


def extract_index_snapshot_metrics(index_snapshot: dict[str, Any]) -> dict[str, Any]:
    if index_snapshot.get("rows"):
        return extract_standard_index_snapshot_metrics(index_snapshot)

    sh = (index_snapshot.get("sh000001", {}).get("data") or {})
    sz = (index_snapshot.get("sz399001", {}).get("data") or {})
    if not sh or not sz:
        return {}

    sh_amount = to_float(sh.get("f48")) or 0.0
    sz_amount = to_float(sz.get("f48")) or 0.0
    sh_change = to_float(sh.get("f170"))
    sz_change = to_float(sz.get("f170"))

    return {
        "actual_trade_date": None,
        "market_turnover_yi": round((sh_amount + sz_amount) / 1e8, 2),
        "previous_market_turnover_yi": None,
        "index_change_pct": round(sh_change / 100, 2) if sh_change is not None else None,
        "sh_index_change_pct": round(sh_change / 100, 2) if sh_change is not None else None,
        "sz_index_change_pct": round(sz_change / 100, 2) if sz_change is not None else None,
    }


def extract_standard_index_snapshot_metrics(index_snapshot: dict[str, Any]) -> dict[str, Any]:
    rows = index_snapshot.get("rows") or []
    by_symbol = {row.get("index_symbol"): row for row in rows}
    sh = by_symbol.get("sh000001", {})
    sz = by_symbol.get("sz399001", {})
    sh_amount = to_float(sh.get("amount_yuan")) or 0.0
    sz_amount = to_float(sz.get("amount_yuan")) or 0.0
    sh_change = to_float(sh.get("change_pct"))
    sz_change = to_float(sz.get("change_pct"))
    return {
        "actual_trade_date": None,
        "market_turnover_yi": round((sh_amount + sz_amount) / 1e8, 2),
        "previous_market_turnover_yi": None,
        "index_change_pct": sh_change,
        "sh_index_change_pct": sh_change,
        "sz_index_change_pct": sz_change,
    }


def load_local_index_turnover_snapshot(
    output_root: str | Path,
    trade_date: str | None,
) -> dict[str, Any]:
    if not trade_date:
        return {
            "rows": [],
            "source": "local_index_turnover_snapshot_missing_date",
            "file": None,
        }
    path = market_cycle_output_dir(output_root, trade_date) / "index_turnover_snapshot.csv"
    if not path.exists():
        return {
            "rows": [],
            "source": "local_index_turnover_snapshot_missing_file",
            "file": str(path),
            "trade_date": trade_date,
        }
    with path.open("r", encoding="utf-8-sig", newline="") as file_obj:
        rows = list(csv.DictReader(file_obj))
    return {
        "rows": rows,
        "source": "local_index_turnover_snapshot_csv",
        "file": str(path),
        "trade_date": trade_date,
    }


def load_local_market_breadth_snapshot(
    output_root: str | Path,
    trade_date: str | None,
) -> dict[str, Any]:
    if not trade_date:
        return {
            "rows": [],
            "source": "local_market_breadth_snapshot_missing_date",
            "file": None,
        }
    path = market_cycle_output_dir(output_root, trade_date) / "market_breadth_snapshot.csv"
    if not path.exists():
        return {
            "rows": [],
            "source": "local_market_breadth_snapshot_missing_file",
            "file": str(path),
            "trade_date": trade_date,
        }
    with path.open("r", encoding="utf-8-sig", newline="") as file_obj:
        csv_rows = list(csv.DictReader(file_obj))
    rows = [market_breadth_csv_row_to_snapshot_row(row) for row in csv_rows]
    return {
        "rows": rows,
        "source": "local_market_breadth_snapshot_csv",
        "file": str(path),
        "trade_date": trade_date,
        "csv_rows": len(csv_rows),
    }


def market_breadth_csv_row_to_snapshot_row(row: dict[str, Any]) -> dict[str, Any]:
    return {
        "f2": row.get("latest_price"),
        "f3": row.get("change_pct"),
        "f4": row.get("change_amount"),
        "f5": row.get("volume"),
        "f6": row.get("amount_yuan"),
        "f8": row.get("turnover_pct"),
        "f12": row.get("code"),
        "f14": row.get("name"),
        "f15": row.get("high"),
        "f16": row.get("low"),
        "f17": row.get("open"),
        "f18": row.get("previous_close"),
        "f20": row.get("total_market_cap_yuan"),
        "f21": row.get("float_market_cap_yuan"),
        "_source": row.get("source") or "local_market_breadth_snapshot_csv",
    }


def find_local_previous_index_turnover_snapshot(
    output_root: str | Path,
    trade_date: str,
    lookback_days: int = 10,
) -> dict[str, Any]:
    checked_dates: list[str] = []
    for candidate in iter_previous_weekdays(trade_date, lookback_days):
        checked_dates.append(candidate)
        payload = load_local_index_turnover_snapshot(output_root, candidate)
        if payload.get("rows"):
            payload["checked_dates"] = checked_dates
            return payload
    return {
        "rows": [],
        "source": "local_previous_index_turnover_snapshot_not_found",
        "file": None,
        "trade_date": None,
        "checked_dates": checked_dates,
    }


def parse_index_rows(payload: dict[str, Any]) -> list[dict[str, Any]]:
    normalized_rows = payload.get("rows")
    if isinstance(normalized_rows, list):
        return [
            {
                "date": str(row.get("date")),
                "open": to_float(row.get("open")),
                "close": to_float(row.get("close")),
                "high": to_float(row.get("high")),
                "low": to_float(row.get("low")),
                "volume": to_float(row.get("volume")),
                "amount_yuan": to_float(row.get("amount_yuan")),
                "amplitude_pct": to_float(row.get("amplitude_pct")),
                "change_pct": to_float(row.get("change_pct")),
                "source": row.get("source") or payload.get("source"),
            }
            for row in normalized_rows
            if row.get("date")
        ]
    klines = (payload.get("data") or {}).get("klines") or []
    rows = []
    for line in klines:
        parts = str(line).split(",")
        if len(parts) < 9:
            continue
        rows.append(
            {
                "date": parts[0],
                "open": to_float(parts[1]),
                "close": to_float(parts[2]),
                "high": to_float(parts[3]),
                "low": to_float(parts[4]),
                "volume": to_float(parts[5]),
                "amount_yuan": to_float(parts[6]),
                "amplitude_pct": to_float(parts[7]),
                "change_pct": to_float(parts[8]),
                "source": payload.get("source") or "eastmoney_index_kline",
            }
        )
    return rows


def latest_index_at_or_before(rows: list[dict[str, Any]], requested_trade_date: str) -> int | None:
    candidates = [idx for idx, row in enumerate(rows) if row["date"] <= requested_trade_date]
    if candidates:
        return candidates[-1]
    return len(rows) - 1 if rows else None


def count_high_board_negative(
    previous_limit_up_rows: list[dict[str, Any]], snapshot_by_code: dict[str, dict[str, Any]]
) -> int:
    count = 0
    for row in previous_limit_up_rows:
        if extract_consecutive_boards(row) < 3:
            continue
        code = extract_code(row)
        snapshot = snapshot_by_code.get(code)
        if not snapshot:
            continue
        change_pct = to_float(snapshot.get("f3"))
        if change_pct is not None and change_pct <= -5:
            count += 1
    return count


def to_float(value: Any) -> float | None:
    if value in (None, "", "-"):
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


LIMIT_UP_POOL_CSV_FIELDS = [
    "trade_date",
    "sequence",
    "code",
    "market",
    "name",
    "latest_price",
    "change_pct",
    "amount_yuan",
    "float_market_cap_yuan",
    "total_market_cap_yuan",
    "turnover_pct",
    "consecutive_boards",
    "first_limit_time",
    "last_limit_time",
    "seal_amount_yuan",
    "failed_open_count",
    "industry",
    "limit_up_days",
    "limit_up_count_in_period",
    "limit_up_stat",
    "source",
]

LIMIT_DOWN_POOL_CSV_FIELDS = [
    "trade_date",
    "sequence",
    "code",
    "market",
    "name",
    "latest_price",
    "change_pct",
    "amount_yuan",
    "float_market_cap_yuan",
    "total_market_cap_yuan",
    "pe_dynamic",
    "turnover_pct",
    "seal_amount_yuan",
    "last_limit_time",
    "limit_board_amount_yuan",
    "consecutive_limit_down_days",
    "open_board_count",
    "industry",
    "source",
]

LIMIT_DOWN_DETECTED_FROM_SNAPSHOT_CSV_FIELDS = [
    "trade_date",
    "sequence",
    "code",
    "name",
    "market_segment",
    "latest_price",
    "change_pct",
    "low",
    "previous_close",
    "calculated_limit_down_price",
    "limit_down_pct",
    "is_closed_at_limit_down",
    "is_touched_limit_down",
    "amount_yuan",
    "turnover_pct",
    "float_market_cap_yuan",
    "total_market_cap_yuan",
    "is_main_board_10cm",
    "is_st_or_delisting",
    "detection_note",
    "source",
]

FAILED_LIMIT_UP_POOL_CSV_FIELDS = [
    "trade_date",
    "sequence",
    "code",
    "market",
    "name",
    "latest_price",
    "limit_up_price",
    "change_pct",
    "amount_yuan",
    "float_market_cap_yuan",
    "total_market_cap_yuan",
    "turnover_pct",
    "first_limit_time",
    "failed_open_count",
    "amplitude_pct",
    "speed_pct",
    "limit_up_days",
    "limit_up_count_in_period",
    "limit_up_stat",
    "industry",
    "source",
]

PREVIOUS_LIMIT_FEEDBACK_CSV_FIELDS = [
    "trade_date",
    "previous_trade_date",
    "sequence",
    "code",
    "market",
    "name",
    "previous_consecutive_boards",
    "previous_first_limit_time",
    "previous_last_limit_time",
    "previous_seal_amount_yuan",
    "previous_failed_open_count",
    "previous_industry",
    "current_name",
    "current_price",
    "current_change_pct",
    "current_change_amount",
    "current_open",
    "current_high",
    "current_low",
    "current_previous_close",
    "current_amount_yuan",
    "current_turnover_pct",
    "current_float_market_cap_yuan",
    "current_total_market_cap_yuan",
    "is_promoted",
    "is_high_board",
    "is_high_board_negative",
    "feedback_status",
    "source",
]

MARKET_BREADTH_SNAPSHOT_CSV_FIELDS = [
    "trade_date",
    "sequence",
    "code",
    "name",
    "market_segment",
    "latest_price",
    "change_pct",
    "change_amount",
    "volume",
    "amount_yuan",
    "turnover_pct",
    "open",
    "high",
    "low",
    "previous_close",
    "float_market_cap_yuan",
    "total_market_cap_yuan",
    "is_main_board_10cm",
    "is_st_or_delisting",
    "breadth_status",
    "source",
]

INDEX_TURNOVER_SNAPSHOT_CSV_FIELDS = [
    "trade_date",
    "sequence",
    "index_symbol",
    "index_code",
    "name",
    "latest_price",
    "change_pct",
    "change_amount",
    "open",
    "high",
    "low",
    "previous_close",
    "volume",
    "amount_yuan",
    "amount_yi",
    "timestamp",
    "source",
]

MARKET_CYCLE_DECISION_TRACE_CSV_FIELDS = [
    "trade_date",
    "sequence",
    "row_type",
    "indicator",
    "indicator_name",
    "meaning",
    "input_value",
    "score",
    "max_score",
    "scoring_rule",
    "decision_reason",
    "result_value",
]


def save_limit_up_pool_csv(output_dir: Path, trade_date: str, payload: dict[str, Any]) -> str:
    path = output_dir / "limit_up_pool.csv"
    rows = normalize_limit_up_pool_rows(trade_date, payload)
    write_csv(path, rows, LIMIT_UP_POOL_CSV_FIELDS)
    return str(path)


def save_limit_down_pool_csv(output_dir: Path, trade_date: str, payload: dict[str, Any]) -> str:
    path = output_dir / "limit_down_pool.csv"
    rows = normalize_limit_down_pool_rows(trade_date, payload)
    write_csv(path, rows, LIMIT_DOWN_POOL_CSV_FIELDS)
    return str(path)


def save_limit_down_detected_from_snapshot_csv(
    output_dir: Path,
    trade_date: str,
    snapshot_payload: dict[str, Any],
) -> str:
    path = output_dir / "limit_down_detected_from_snapshot.csv"
    rows = detect_limit_down_rows_from_snapshot(trade_date, snapshot_payload.get("rows", []))
    write_csv(path, rows, LIMIT_DOWN_DETECTED_FROM_SNAPSHOT_CSV_FIELDS)
    return str(path)


def save_failed_limit_up_pool_csv(output_dir: Path, trade_date: str, payload: dict[str, Any]) -> str:
    path = output_dir / "failed_limit_up_pool.csv"
    rows = normalize_failed_limit_up_pool_rows(trade_date, payload)
    write_csv(path, rows, FAILED_LIMIT_UP_POOL_CSV_FIELDS)
    return str(path)


def save_market_breadth_snapshot_csv(
    output_dir: Path,
    trade_date: str,
    payload: dict[str, Any],
) -> str:
    path = output_dir / "market_breadth_snapshot.csv"
    rows = normalize_market_breadth_snapshot_rows(trade_date, payload)
    write_csv(path, rows, MARKET_BREADTH_SNAPSHOT_CSV_FIELDS)
    return str(path)


def save_index_turnover_snapshot_csv(
    output_dir: Path,
    trade_date: str,
    payload: dict[str, Any],
) -> str:
    path = output_dir / "index_turnover_snapshot.csv"
    rows = normalize_index_turnover_snapshot_rows(trade_date, payload)
    write_csv(path, rows, INDEX_TURNOVER_SNAPSHOT_CSV_FIELDS)
    return str(path)


def save_market_cycle_decision_trace_csv(
    output_dir: Path,
    result: MarketCycleResult,
) -> str:
    path = output_dir / "market_cycle_decision_trace.csv"
    rows = build_market_cycle_decision_trace_rows(result)
    write_csv(path, rows, MARKET_CYCLE_DECISION_TRACE_CSV_FIELDS)
    return str(path)


def build_market_cycle_decision_trace_rows(result: MarketCycleResult) -> list[dict[str, Any]]:
    signals = result.signals or {}
    factor_values = signals.get("factor_values", {})
    normalized_factors = signals.get("normalized_factors", {})
    factor_specs = [
        (
            "F1_limit_up_rate",
            "F1 涨停率",
            "今日涨停家数 / 可交易样本数，衡量绝对进攻动能",
            "归一化后进入多头指数，权重25%",
        ),
        (
            "F2_seal_rate",
            "F2 封板率",
            "涨停家数 / (涨停家数 + 炸板家数)，衡量封板质量",
            "归一化后进入多头指数，权重15%",
        ),
        (
            "F3_next_day_premium_pct",
            "F3 昨日涨停今表现",
            "昨日涨停股今日平均涨跌幅，衡量打板次日赚钱效应",
            "归一化后进入多头指数，权重25%",
        ),
        (
            "F4_promotion_rate",
            "F4 连板晋级率",
            "昨日涨停股今日继续涨停比例，衡量接力意愿",
            "归一化后进入多头指数，权重20%",
        ),
        (
            "F5_highest_boards",
            "F5 最高连板高度",
            "今日最高连续涨停天数，衡量情绪空间",
            "归一化后进入多头指数，权重15%",
        ),
        (
            "F6_limit_down_rate",
            "F6 跌停率",
            "今日跌停家数 / 可交易样本数，衡量空头恐慌",
            "归一化后进入空头指数，权重56%",
        ),
        (
            "F7_high_board_negative_count",
            "F7 高位负反馈",
            "昨日高位连板股今日重挫家数，衡量亏钱效应扩散",
            "归一化后进入空头指数，权重44%",
        ),
    ]
    rows = []
    for sequence, (indicator, name, meaning, rule) in enumerate(factor_specs, start=1):
        raw_value = factor_values.get(indicator)
        norm_value = normalized_factors.get(indicator)
        rows.append(
            decision_component_row(
                result.trade_date,
                sequence,
                indicator,
                name,
                meaning,
                raw_value,
                norm_value,
                100,
                f"过去60个交易日滚动Min-Max归一化；{rule}",
            )
        )
    total_score = result.score
    risk_flags_text = "、".join(result.risk_flags) if result.risk_flags else "无"
    macro_cycle = signals.get("macro_cycle", {})
    macro_factor_values = macro_cycle.get("factor_values", {})
    macro_smoothed_factors = macro_cycle.get("smoothed_factors", {})
    macro_factor_scores = macro_cycle.get("factor_scores", {})
    rows.extend(
        [
            decision_summary_row(
                result.trade_date,
                8,
                "bull_score",
                "多头进攻指数",
                "F1-F5归一化后按权重加总",
                format_multi_value(
                    {
                        "F1": normalized_factors.get("F1_limit_up_rate"),
                        "F2": normalized_factors.get("F2_seal_rate"),
                        "F3": normalized_factors.get("F3_next_day_premium_pct"),
                        "F4": normalized_factors.get("F4_promotion_rate"),
                        "F5": normalized_factors.get("F5_highest_boards"),
                    }
                ),
                result.bull_score,
                100,
                "0.25*F1 + 0.15*F2 + 0.25*F3 + 0.20*F4 + 0.15*F5",
                f"多头进攻指数为{result.bull_score}",
                result.bull_score,
            ),
            decision_summary_row(
                result.trade_date,
                9,
                "bear_score",
                "空头恐慌指数",
                "F6-F7归一化后按权重加总",
                format_multi_value(
                    {
                        "F6": normalized_factors.get("F6_limit_down_rate"),
                        "F7": normalized_factors.get("F7_high_board_negative_count"),
                    }
                ),
                result.bear_score,
                100,
                "0.56*F6 + 0.44*F7",
                f"空头恐慌指数为{result.bear_score}",
                result.bear_score,
            ),
            decision_summary_row(
                result.trade_date,
                10,
                "sentiment_total",
                "情绪综合得分",
                "多头进攻指数减空头恐慌指数，理论区间[-100,100]",
                format_multi_value(
                    {
                        "bull_score": result.bull_score,
                        "bear_score": result.bear_score,
                        "delta_score": result.delta_score,
                        "normalization_window_days": signals.get("normalization_window_days"),
                    }
                ),
                total_score,
                100,
                "S_total = S_bull - S_bear；delta = 今日S_total - 前一交易日S_total",
                f"情绪综合得分为{total_score}，较前一交易日变化{result.delta_score}",
                total_score,
            ),
            decision_summary_row(
                result.trade_date,
                11,
                "history_path_factors",
                "历史路径因子",
                "讨论3新增的路径依赖特征，用于防止周期状态频繁闪烁",
                format_multi_value(
                    {
                        "previous_regime": signals.get("previous_regime"),
                        "static_regime": signals.get("static_regime"),
                        "ema_score": signals.get("ema_score"),
                        "velocity_score": signals.get("velocity_score"),
                        "acceleration_score": signals.get("acceleration_score"),
                        "ice_days_count": signals.get("ice_days_count"),
                        "climax_days_count": signals.get("climax_days_count"),
                    }
                ),
                "",
                "",
                "EMA(3)平滑；velocity=S_t-EMA_{t-1}；acceleration=velocity_t-velocity_{t-1}；最终状态受上一状态转移约束",
                f"上一连续状态为{signals.get('previous_regime')}，静态候选为{signals.get('static_regime')}，最终进入{result.regime}",
                format_multi_value(
                    {
                        "previous_regime": signals.get("previous_regime"),
                        "static_regime": signals.get("static_regime"),
                        "final_regime": result.regime,
                    }
                ),
            ),
            decision_summary_row(
                result.trade_date,
                12,
                "risk_flags",
                "风险标记",
                "根据跌停、炸板、晋级、负溢价、高位反馈和情绪斜率触发风险提示",
                risk_flags_text,
                "",
                "",
                "跌停>=10；炸板率>=35%；晋级率<25%；昨日涨停平均溢价<-2%；高标负反馈>=3；空头>=70；delta<=-20",
                f"触发风险标记：{risk_flags_text}",
                risk_flags_text,
            ),
            decision_summary_row(
                result.trade_date,
                13,
                "regime",
                "周期判断",
                "根据S_total、delta、EMA速度/加速度、上一周期状态和高位负反馈映射五阶段情绪周期",
                format_multi_value(
                    {
                        "sentiment_total": total_score,
                        "bull_score": result.bull_score,
                        "bear_score": result.bear_score,
                        "delta_score": result.delta_score,
                        "bear_delta": signals.get("bear_delta"),
                        "velocity_score": signals.get("velocity_score"),
                        "acceleration_score": signals.get("acceleration_score"),
                    }
                ),
                "",
                "",
                "退潮不能直接跳高潮；冰点需多头脉冲进入酝酿；酝酿失败退冰点；发酵遇大面转退潮；高潮转弱进退潮",
                f"情绪分{total_score}，delta={result.delta_score}，速度={signals.get('velocity_score')}，判定为{result.regime}",
                result.regime,
            ),
            decision_summary_row(
                result.trade_date,
                14,
                "macro_cycle",
                "大周期环境",
                "市场环境大周期，作为短线打板状态机的总仓位与策略白名单过滤器",
                format_multi_value(
                    {
                        "macro_regime": macro_cycle.get("regime"),
                        "previous_macro": macro_cycle.get("previous_regime"),
                        "static_macro": macro_cycle.get("static_regime"),
                        "macro_score": macro_cycle.get("score"),
                        "macro_delta": macro_cycle.get("delta_score"),
                        "position_limit": macro_cycle.get("position_limit"),
                    }
                ),
                macro_cycle.get("score"),
                100,
                "S_macro=0.25*S1+0.30*S2+0.15*S3+0.15*S4+0.15*S5；双阈值滞后: 入牛>58/出牛<50/入熊<30/出熊>38",
                f"大周期为{macro_cycle.get('regime')}，总仓位上限{macro_cycle.get('position_limit')}",
                format_multi_value(
                    {
                        "regime": macro_cycle.get("regime"),
                        "position_limit": macro_cycle.get("position_limit"),
                        "strategy_whitelist": ",".join(macro_cycle.get("strategy_whitelist", [])),
                    }
                ),
            ),
            decision_summary_row(
                result.trade_date,
                15,
                "macro_factors",
                "大周期因子",
                "M1量能偏离、M2 MA20宽度、M3中位涨跌、M4强弱比、M5小盘相对动能",
                format_multi_value(
                    {
                        "M1": macro_factor_values.get("M1_volume_deviation"),
                        "M2": macro_factor_values.get("M2_above_ma20_rate"),
                        "M3": macro_factor_values.get("M3_median_return_pct"),
                        "M4": macro_factor_values.get("M4_up_down_ratio"),
                        "M5": macro_factor_values.get("M5_style_momentum_pct"),
                    }
                ),
                format_multi_value(macro_factor_scores),
                100,
                "原始因子先SMA5平滑再规则打分；历史不足的M2/M5使用中性50分并记录data_quality",
                format_multi_value(
                    {
                        "M1_smooth": macro_smoothed_factors.get("M1_volume_deviation"),
                        "M2_smooth": macro_smoothed_factors.get("M2_above_ma20_rate"),
                        "M3_smooth": macro_smoothed_factors.get("M3_median_return_pct"),
                        "M4_smooth": macro_smoothed_factors.get("M4_up_down_ratio"),
                        "M5_smooth": macro_smoothed_factors.get("M5_style_momentum_pct"),
                    }
                ),
                format_multi_value(macro_factor_scores),
            ),
            decision_summary_row(
                result.trade_date,
                16,
                "trade_policy",
                "交易策略",
                "根据小周期、风险标记和大周期仓位上限输出攻击级别、是否允许交易、单票仓位上限",
                format_multi_value(
                    {
                        "regime": result.regime,
                        "macro_regime": macro_cycle.get("regime"),
                        "risk_flags": risk_flags_text,
                    }
                ),
                "",
                "",
                "最终仓位=min(小周期建议仓位, 大周期仓位上限)；大周期系统熊市强制空仓",
                f"{result.regime}周期，建议{result.attack_level}，allow_trade={result.allow_trade}，max_position_pct={result.max_position_pct}",
                format_multi_value(
                    {
                        "attack_level": result.attack_level,
                        "allow_trade": result.allow_trade,
                        "max_position_pct": result.max_position_pct,
                        "status": result.status,
                    }
                ),
            ),
        ]
    )
    return rows


def decision_component_row(
    trade_date: str,
    sequence: int,
    indicator: str,
    indicator_name: str,
    meaning: str,
    input_value: Any,
    score: Any,
    max_score: Any,
    scoring_rule: str,
) -> dict[str, Any]:
    return {
        "trade_date": trade_date,
        "sequence": sequence,
        "row_type": "component",
        "indicator": indicator,
        "indicator_name": indicator_name,
        "meaning": meaning,
        "input_value": input_value,
        "score": score,
        "max_score": max_score,
        "scoring_rule": scoring_rule,
        "decision_reason": f"输入值为{input_value}，该项得分{score}/{max_score}",
        "result_value": score,
    }


def decision_summary_row(
    trade_date: str,
    sequence: int,
    indicator: str,
    indicator_name: str,
    meaning: str,
    input_value: Any,
    score: Any,
    max_score: Any,
    scoring_rule: str,
    decision_reason: str,
    result_value: Any,
) -> dict[str, Any]:
    return {
        "trade_date": trade_date,
        "sequence": sequence,
        "row_type": "summary",
        "indicator": indicator,
        "indicator_name": indicator_name,
        "meaning": meaning,
        "input_value": input_value,
        "score": score,
        "max_score": max_score,
        "scoring_rule": scoring_rule,
        "decision_reason": decision_reason,
        "result_value": result_value,
    }


def count_severe_risk_flags(risk_flags: list[str]) -> int:
    severe_flags = {"昨日涨停负溢价", "高位股负反馈"}
    return len(severe_flags.intersection(risk_flags))


def format_multi_value(values: dict[str, Any]) -> str:
    return "; ".join(f"{key}={value}" for key, value in values.items())


def save_previous_limit_feedback_csv(
    output_dir: Path,
    trade_date: str,
    previous_trade_date: str,
    previous_limit_payload: dict[str, Any],
    all_a_snapshot_payload: dict[str, Any],
    today_limit_payload: dict[str, Any],
) -> str:
    path = output_dir / "previous_limit_feedback.csv"
    rows = normalize_previous_limit_feedback_rows(
        trade_date,
        previous_trade_date,
        previous_limit_payload,
        all_a_snapshot_payload,
        today_limit_payload,
    )
    write_csv(path, rows, PREVIOUS_LIMIT_FEEDBACK_CSV_FIELDS)
    return str(path)


def normalize_limit_up_pool_rows(trade_date: str, payload: dict[str, Any]) -> list[dict[str, Any]]:
    rows = []
    for sequence, item in enumerate(extract_pool_rows(payload), start=1):
        zttj = item.get("zttj") if isinstance(item.get("zttj"), dict) else {}
        days = zttj.get("days", "")
        count = zttj.get("ct", "")
        rows.append(
            {
                "trade_date": trade_date,
                "sequence": sequence,
                "code": extract_code(item),
                "market": item.get("m", ""),
                "name": extract_name(item),
                "latest_price": scale_number(item.get("p"), 1000),
                "change_pct": to_float(item.get("zdp")),
                "amount_yuan": to_float(item.get("amount")),
                "float_market_cap_yuan": to_float(item.get("ltsz")),
                "total_market_cap_yuan": to_float(item.get("tshare")),
                "turnover_pct": to_float(item.get("hs")),
                "consecutive_boards": int(to_float(item.get("lbc")) or 0),
                "first_limit_time": format_hhmmss(item.get("fbt")),
                "last_limit_time": format_hhmmss(item.get("lbt")),
                "seal_amount_yuan": to_float(item.get("fund")),
                "failed_open_count": int(to_float(item.get("zbc")) or 0),
                "industry": item.get("hybk", ""),
                "limit_up_days": days,
                "limit_up_count_in_period": count,
                "limit_up_stat": f"{days}/{count}" if days != "" or count != "" else "",
                "source": "eastmoney_getTopicZTPool",
            }
        )
    return rows


def normalize_limit_down_pool_rows(trade_date: str, payload: dict[str, Any]) -> list[dict[str, Any]]:
    rows = []
    for sequence, item in enumerate(extract_pool_rows(payload), start=1):
        rows.append(
            {
                "trade_date": trade_date,
                "sequence": sequence,
                "code": extract_code(item),
                "market": item.get("m", ""),
                "name": extract_name(item),
                "latest_price": scale_number(item.get("p"), 1000),
                "change_pct": to_float(item.get("zdp")),
                "amount_yuan": to_float(item.get("amount")),
                "float_market_cap_yuan": to_float(item.get("ltsz")),
                "total_market_cap_yuan": to_float(item.get("tshare")),
                "pe_dynamic": to_float(item.get("pe")),
                "turnover_pct": to_float(item.get("hs")),
                "seal_amount_yuan": to_float(item.get("fund")),
                "last_limit_time": format_hhmmss(item.get("lbt")),
                "limit_board_amount_yuan": to_float(item.get("fba")),
                "consecutive_limit_down_days": int(to_float(item.get("days")) or 0),
                "open_board_count": int(to_float(item.get("oc")) or 0),
                "industry": item.get("hybk", ""),
                "source": "eastmoney_getTopicDTPool",
            }
        )
    return rows


def normalize_failed_limit_up_pool_rows(trade_date: str, payload: dict[str, Any]) -> list[dict[str, Any]]:
    rows = []
    for sequence, item in enumerate(extract_pool_rows(payload), start=1):
        zttj = item.get("zttj") if isinstance(item.get("zttj"), dict) else {}
        days = zttj.get("days", "")
        count = zttj.get("ct", "")
        rows.append(
            {
                "trade_date": trade_date,
                "sequence": sequence,
                "code": extract_code(item),
                "market": item.get("m", ""),
                "name": extract_name(item),
                "latest_price": scale_number(item.get("p"), 1000),
                "limit_up_price": scale_number(item.get("ztp"), 1000),
                "change_pct": to_float(item.get("zdp")),
                "amount_yuan": to_float(item.get("amount")),
                "float_market_cap_yuan": to_float(item.get("ltsz")),
                "total_market_cap_yuan": to_float(item.get("tshare")),
                "turnover_pct": to_float(item.get("hs")),
                "first_limit_time": format_hhmmss(item.get("fbt")),
                "failed_open_count": int(to_float(item.get("zbc")) or 0),
                "amplitude_pct": to_float(item.get("zf")),
                "speed_pct": to_float(item.get("zs")),
                "limit_up_days": days,
                "limit_up_count_in_period": count,
                "limit_up_stat": f"{days}/{count}" if days != "" or count != "" else "",
                "industry": item.get("hybk", ""),
                "source": "eastmoney_getTopicZBPool",
            }
        )
    return rows


def normalize_market_breadth_snapshot_rows(
    trade_date: str,
    payload: dict[str, Any],
) -> list[dict[str, Any]]:
    rows = []
    for sequence, item in enumerate(payload.get("rows", []), start=1):
        code = extract_code(item)
        name = extract_name(item)
        change_pct = to_float(item.get("f3"))
        rows.append(
            {
                "trade_date": trade_date,
                "sequence": sequence,
                "code": code,
                "name": name,
                "market_segment": classify_market_segment(code),
                "latest_price": to_float(item.get("f2")),
                "change_pct": change_pct,
                "change_amount": to_float(item.get("f4")),
                "volume": to_float(item.get("f5")),
                "amount_yuan": to_float(item.get("f6")),
                "turnover_pct": to_float(item.get("f8")),
                "open": to_float(item.get("f17")),
                "high": to_float(item.get("f15")),
                "low": to_float(item.get("f16")),
                "previous_close": to_float(item.get("f18")),
                "float_market_cap_yuan": to_float(item.get("f21")),
                "total_market_cap_yuan": to_float(item.get("f20")),
                "is_main_board_10cm": is_main_board_10cm(code, name),
                "is_st_or_delisting": is_st_or_delisting(name),
                "breadth_status": classify_breadth_status(change_pct),
                "source": item.get("_source", payload.get("source", "eastmoney_all_a_snapshot")),
            }
        )
    return rows


def normalize_index_turnover_snapshot_rows(
    trade_date: str,
    payload: dict[str, Any],
) -> list[dict[str, Any]]:
    rows = []
    for sequence, item in enumerate(payload.get("rows", []), start=1):
        rows.append(
            {
                "trade_date": trade_date,
                "sequence": sequence,
                "index_symbol": str(item.get("index_symbol", "")).strip(),
                "index_code": item.get("index_code", ""),
                "name": item.get("name", ""),
                "latest_price": to_float(item.get("latest_price")),
                "change_pct": to_float(item.get("change_pct")),
                "change_amount": to_float(item.get("change_amount")),
                "open": to_float(item.get("open")),
                "high": to_float(item.get("high")),
                "low": to_float(item.get("low")),
                "previous_close": to_float(item.get("previous_close")),
                "volume": to_float(item.get("volume")),
                "amount_yuan": to_float(item.get("amount_yuan")),
                "amount_yi": to_float(item.get("amount_yi")),
                "timestamp": item.get("timestamp", ""),
                "source": item.get("source", payload.get("source", "tencent_index_quote")),
            }
        )
    return rows


def summarize_index_turnover_snapshot(rows: list[dict[str, Any]]) -> dict[str, Any]:
    by_symbol = {row.get("index_symbol"): row for row in rows}
    total_amount_yuan = sum(
        to_float(by_symbol.get(symbol, {}).get("amount_yuan")) or 0
        for symbol in ("sh000001", "sz399001")
    )
    return {
        "row_count": len(rows),
        "market_turnover_yuan": round(total_amount_yuan, 2),
        "market_turnover_yi": round(total_amount_yuan / 1e8, 2),
        "sh_turnover_yi": to_float(by_symbol.get("sh000001", {}).get("amount_yi")),
        "sz_turnover_yi": to_float(by_symbol.get("sz399001", {}).get("amount_yi")),
        "sh_index_change_pct": to_float(by_symbol.get("sh000001", {}).get("change_pct")),
        "sz_index_change_pct": to_float(by_symbol.get("sz399001", {}).get("change_pct")),
    }


def summarize_market_breadth_snapshot(rows: list[dict[str, Any]]) -> dict[str, Any]:
    known_rows = [row for row in rows if row.get("breadth_status") != "unknown"]
    main_board_rows = [row for row in rows if row.get("is_main_board_10cm")]
    main_board_known_rows = [
        row for row in main_board_rows if row.get("breadth_status") != "unknown"
    ]
    return {
        "row_count": len(rows),
        "price_available_count": len(known_rows),
        "advancers": count_breadth_status(known_rows, "up"),
        "decliners": count_breadth_status(known_rows, "down"),
        "flat_count": count_breadth_status(known_rows, "flat"),
        "unknown_count": count_breadth_status(rows, "unknown"),
        "main_board_10cm_count": len(main_board_rows),
        "main_board_10cm_advancers": count_breadth_status(main_board_known_rows, "up"),
        "main_board_10cm_decliners": count_breadth_status(main_board_known_rows, "down"),
        "main_board_10cm_flat_count": count_breadth_status(main_board_known_rows, "flat"),
        "total_amount_yuan": round(
            sum(to_float(row.get("amount_yuan")) or 0 for row in rows), 2
        ),
        "main_board_10cm_amount_yuan": round(
            sum(to_float(row.get("amount_yuan")) or 0 for row in main_board_rows), 2
        ),
    }


def count_breadth_status(rows: list[dict[str, Any]], status: str) -> int:
    return sum(1 for row in rows if row.get("breadth_status") == status)


def classify_breadth_status(change_pct: float | None) -> str:
    if change_pct is None:
        return "unknown"
    if change_pct > 0:
        return "up"
    if change_pct < 0:
        return "down"
    return "flat"


def normalize_previous_limit_feedback_rows(
    trade_date: str,
    previous_trade_date: str,
    previous_limit_payload: dict[str, Any],
    all_a_snapshot_payload: dict[str, Any],
    today_limit_payload: dict[str, Any],
) -> list[dict[str, Any]]:
    snapshot_by_code = {
        extract_code(row): row for row in all_a_snapshot_payload.get("rows", []) if extract_code(row)
    }
    today_limit_codes = {
        extract_code(row) for row in extract_pool_rows(today_limit_payload) if extract_code(row)
    }
    rows = []
    for sequence, item in enumerate(extract_pool_rows(previous_limit_payload), start=1):
        code = extract_code(item)
        snapshot = snapshot_by_code.get(code, {})
        current_change_pct = to_float(snapshot.get("f3"))
        previous_consecutive_boards = extract_consecutive_boards(item)
        is_promoted = code in today_limit_codes
        is_high_board = previous_consecutive_boards >= 3
        is_high_board_negative = (
            bool(is_high_board)
            and current_change_pct is not None
            and current_change_pct <= -5
        )
        rows.append(
            {
                "trade_date": trade_date,
                "previous_trade_date": previous_trade_date,
                "sequence": sequence,
                "code": code,
                "market": item.get("m", ""),
                "name": extract_name(item),
                "previous_consecutive_boards": previous_consecutive_boards,
                "previous_first_limit_time": format_hhmmss(item.get("fbt")),
                "previous_last_limit_time": format_hhmmss(item.get("lbt")),
                "previous_seal_amount_yuan": to_float(item.get("fund")),
                "previous_failed_open_count": int(to_float(item.get("zbc")) or 0),
                "previous_industry": item.get("hybk", ""),
                "current_name": extract_name(snapshot) if snapshot else "",
                "current_price": to_float(snapshot.get("f2")),
                "current_change_pct": current_change_pct,
                "current_change_amount": to_float(snapshot.get("f4")),
                "current_open": to_float(snapshot.get("f17")),
                "current_high": to_float(snapshot.get("f15")),
                "current_low": to_float(snapshot.get("f16")),
                "current_previous_close": to_float(snapshot.get("f18")),
                "current_amount_yuan": to_float(snapshot.get("f6")),
                "current_turnover_pct": to_float(snapshot.get("f8")),
                "current_float_market_cap_yuan": to_float(snapshot.get("f21")),
                "current_total_market_cap_yuan": to_float(snapshot.get("f20")),
                "is_promoted": is_promoted,
                "is_high_board": is_high_board,
                "is_high_board_negative": is_high_board_negative,
                "feedback_status": classify_previous_limit_feedback(
                    bool(snapshot), is_promoted, is_high_board_negative, current_change_pct
                ),
                "source": "eastmoney_previous_limit_up_pool_plus_current_snapshot",
            }
        )
    return rows


def classify_previous_limit_feedback(
    has_snapshot: bool,
    is_promoted: bool,
    is_high_board_negative: bool,
    current_change_pct: float | None,
) -> str:
    if not has_snapshot:
        return "no_snapshot"
    if is_promoted:
        return "promoted"
    if is_high_board_negative:
        return "high_board_negative"
    if current_change_pct is None:
        return "unknown"
    if current_change_pct > 0:
        return "positive"
    if current_change_pct < 0:
        return "negative"
    return "flat"


def scale_number(value: Any, divisor: float) -> float | None:
    number = to_float(value)
    if number is None:
        return None
    return number / divisor


def format_hhmmss(value: Any) -> str:
    if value in (None, "", "-"):
        return ""
    text = str(value)
    if "." in text:
        text = text.split(".", 1)[0]
    return text.zfill(6)


def write_csv(path: Path, rows: list[dict[str, Any]], fieldnames: list[str]) -> None:
    with path.open("w", encoding="utf-8-sig", newline="") as file:
        writer = csv.DictWriter(file, fieldnames=fieldnames)
        writer.writeheader()
        for row in rows:
            writer.writerow(row)


def write_json(path: Path, payload: dict[str, Any]) -> None:
    path.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True),
        encoding="utf-8",
    )
