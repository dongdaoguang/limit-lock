#!/usr/bin/env python3
"""Serve a local market-cycle dashboard backed by the outputs directory."""

from __future__ import annotations

import argparse
import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import urlparse
import webbrowser


PROJECT_ROOT = Path(__file__).resolve().parents[1]
DASHBOARD_FILE = PROJECT_ROOT / "dashboard" / "market_cycle_dashboard.html"


def first_present(*values: Any) -> Any:
    for value in values:
        if value is not None:
            return value
    return None


def to_float(value: Any) -> float | None:
    if value is None or value == "":
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def normalize_trade_date(value: Any, fallback: str) -> str:
    raw = str(value or fallback)
    digits = "".join(char for char in raw if char.isdigit())
    if len(digits) == 8:
        return f"{digits[:4]}-{digits[4:6]}-{digits[6:8]}"
    return raw


def load_market_cycle_rows(output_root: Path) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for result_path in sorted(output_root.glob("*/1_market_cycle/result.json")):
        try:
            payload = json.loads(result_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as error:
            rows.append(
                {
                    "trade_date": normalize_trade_date(None, result_path.parents[1].name),
                    "source_file": str(result_path),
                    "error": str(error),
                }
            )
            continue

        next_context = payload.get("next_context") or {}
        signals = payload.get("signals") or {}
        macro_cycle = (
            payload.get("macro_cycle")
            or next_context.get("macro_cycle")
            or signals.get("macro_cycle")
            or {}
        )
        trade_date = normalize_trade_date(
            first_present(payload.get("trade_date"), next_context.get("trade_date")),
            result_path.parents[1].name,
        )
        rows.append(
            {
                "trade_date": trade_date,
                "macro_score": to_float(
                    first_present(
                        payload.get("macro_score"),
                        next_context.get("macro_score"),
                        macro_cycle.get("score"),
                    )
                ),
                "macro_regime": first_present(
                    payload.get("macro_regime"),
                    next_context.get("macro_regime"),
                    macro_cycle.get("regime"),
                ),
                "macro_position_limit": to_float(
                    first_present(
                        payload.get("macro_position_limit"),
                        next_context.get("macro_position_limit"),
                        macro_cycle.get("position_limit"),
                    )
                ),
                "sentiment_score": to_float(
                    first_present(
                        payload.get("score"),
                        next_context.get("market_score"),
                        signals.get("sentiment_total"),
                    )
                ),
                "sentiment_regime": first_present(
                    payload.get("regime"),
                    next_context.get("market_regime"),
                ),
                "bull_score": to_float(first_present(payload.get("bull_score"), signals.get("bull_score"))),
                "bear_score": to_float(first_present(payload.get("bear_score"), signals.get("bear_score"))),
                "allow_trade": first_present(payload.get("allow_trade"), next_context.get("allow_trade")),
                "attack_level": first_present(payload.get("attack_level"), next_context.get("attack_level")),
                "max_position_pct": to_float(
                    first_present(payload.get("max_position_pct"), next_context.get("max_position_pct"))
                ),
                "risk_flags": first_present(payload.get("risk_flags"), next_context.get("risk_flags"), []),
                "source_file": str(result_path),
            }
        )
    return sorted(rows, key=lambda row: row.get("trade_date") or "")


class MarketCycleDashboardHandler(BaseHTTPRequestHandler):
    output_root = PROJECT_ROOT / "outputs"

    def log_message(self, format: str, *args: Any) -> None:
        return

    def do_GET(self) -> None:
        path = urlparse(self.path).path
        if path in {"/", "/dashboard", "/dashboard/market_cycle_dashboard.html"}:
            self._send_file(DASHBOARD_FILE, "text/html; charset=utf-8")
            return
        if path == "/api/market-cycle":
            rows = load_market_cycle_rows(self.output_root)
            payload = {
                "count": len([row for row in rows if not row.get("error")]),
                "rows": rows,
                "output_root": str(self.output_root),
                "latest_trade_date": rows[-1]["trade_date"] if rows else None,
            }
            self._send_json(payload)
            return
        self.send_error(404, "Not found")

    def _send_file(self, path: Path, content_type: str) -> None:
        try:
            body = path.read_bytes()
        except OSError:
            self.send_error(404, "Dashboard file not found")
            return
        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("Cache-Control", "no-store")
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _send_json(self, payload: dict[str, Any]) -> None:
        body = json.dumps(payload, ensure_ascii=False, indent=2).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--output-root", default=str(PROJECT_ROOT / "outputs"))
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--open", action="store_true", help="Open the dashboard in the default browser")
    args = parser.parse_args()

    handler = type(
        "ConfiguredMarketCycleDashboardHandler",
        (MarketCycleDashboardHandler,),
        {"output_root": Path(args.output_root).resolve()},
    )
    server = ThreadingHTTPServer((args.host, args.port), handler)
    url = f"http://{args.host}:{args.port}/"
    print(f"Market cycle dashboard: {url}")
    print(f"Reading outputs from: {handler.output_root}")
    if args.open:
        webbrowser.open(url)
    server.serve_forever()


if __name__ == "__main__":
    main()
