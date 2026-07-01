#!/usr/bin/env python3
"""Fetch candidate daily K-line data with mootdx and write local CSV cache."""

from __future__ import annotations

import argparse
import csv
import os
import socket
from pathlib import Path
from typing import Any

from limit_lock.output_paths import kline_cache_output_dir, market_cycle_output_dir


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

KLINE_FIELDS = [
    "trade_date",
    "code",
    "name",
    "open",
    "high",
    "low",
    "close",
    "volume",
    "amount",
    "turnover_pct",
    "change_pct",
    "source",
]


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--date", required=True, help="Trade date, YYYY-MM-DD.")
    parser.add_argument(
        "--candidate-csv",
        default=None,
        help="Candidate CSV with code/name and optional float market cap.",
    )
    parser.add_argument("--output-root", default="outputs", help="Workflow output root directory.")
    parser.add_argument("--offset", type=int, default=180, help="Number of daily bars to request.")
    parser.add_argument("--limit", type=int, default=0, help="Optional max number of candidates.")
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    ensure_runtime_home()

    from mootdx.quotes import Quotes

    candidate_csv = Path(args.candidate_csv) if args.candidate_csv else market_cycle_output_dir(args.output_root, args.date) / "limit_up_pool.csv"
    candidates = read_candidates(candidate_csv, args.limit)
    out_dir = kline_cache_output_dir(args.output_root, args.date)
    out_dir.mkdir(parents=True, exist_ok=True)

    client, server = build_client(Quotes)
    all_rows: list[dict[str, Any]] = []
    coverage: list[dict[str, Any]] = []

    for index, candidate in enumerate(candidates, start=1):
        code = candidate["code"]
        name = candidate.get("name", "")
        print(f"[{index}/{len(candidates)}] fetch {code} {name}")
        try:
            df = client.bars(symbol=code, frequency=9, start=0, offset=args.offset)
            rows = normalize_rows(df, candidate, args.date)
            rows = rows[-args.offset :]
            write_csv(out_dir / f"{code}_kline.csv", KLINE_FIELDS, rows)
            all_rows.extend(rows)
            coverage.append(
                {
                    "code": code,
                    "name": name,
                    "status": "ok" if rows else "empty",
                    "row_count": len(rows),
                    "min_date": rows[0]["trade_date"] if rows else "",
                    "max_date": rows[-1]["trade_date"] if rows else "",
                    "has_120_rows": "yes" if len(rows) >= 120 else "no",
                    "source": f"mootdx:{server[0]}:{server[1]}",
                    "error": "",
                }
            )
        except Exception as exc:  # noqa: BLE001 - batch fetch should continue per stock.
            coverage.append(
                {
                    "code": code,
                    "name": name,
                    "status": "error",
                    "row_count": 0,
                    "min_date": "",
                    "max_date": "",
                    "has_120_rows": "no",
                    "source": f"mootdx:{server[0]}:{server[1]}",
                    "error": f"{type(exc).__name__}: {exc}",
                }
            )

    write_csv(out_dir / "all_candidate_kline.csv", KLINE_FIELDS, all_rows)
    write_csv(
        out_dir / "coverage_report.csv",
        ["code", "name", "status", "row_count", "min_date", "max_date", "has_120_rows", "source", "error"],
        coverage,
    )
    ok_count = sum(1 for item in coverage if item["status"] == "ok")
    enough_count = sum(1 for item in coverage if item["has_120_rows"] == "yes")
    print(f"done: {ok_count}/{len(coverage)} fetched, {enough_count}/{len(coverage)} have >=120 rows")
    print(f"output: {out_dir}")
    return 0


def ensure_runtime_home() -> None:
    runtime_home = Path.cwd() / ".runtime_home"
    runtime_home.mkdir(parents=True, exist_ok=True)
    os.environ["HOME"] = str(runtime_home)


def build_client(quotes_cls: Any) -> tuple[Any, tuple[str, int]]:
    for server in TDX_SERVERS:
        if not probe_server(server):
            continue
        try:
            return quotes_cls.factory(market="std", server=server), server
        except Exception:
            continue
    return quotes_cls.factory(market="std", bestip=True), ("bestip", 0)


def probe_server(server: tuple[str, int], timeout: float = 2.0) -> bool:
    try:
        with socket.create_connection(server, timeout=timeout):
            return True
    except OSError:
        return False


def read_candidates(path: Path, limit: int) -> list[dict[str, Any]]:
    with path.open(newline="", encoding="utf-8-sig") as handle:
        rows = list(csv.DictReader(handle))
    result = []
    seen = set()
    for row in rows:
        code = normalize_code(row.get("code", ""))
        if not code or code in seen:
            continue
        seen.add(code)
        row["code"] = code
        result.append(row)
        if limit and len(result) >= limit:
            break
    return result


def normalize_rows(df: Any, candidate: dict[str, Any], trade_date: str) -> list[dict[str, Any]]:
    if df is None or getattr(df, "empty", True):
        return []

    records = df.reset_index(drop=True).to_dict("records")
    records.sort(key=lambda item: str(item.get("datetime", "")))

    rows: list[dict[str, Any]] = []
    previous_close: float | None = None
    float_shares = infer_float_shares(candidate)
    for record in records:
        row_date = str(record.get("datetime", ""))[:10]
        if not row_date or row_date > trade_date:
            continue
        close = to_float(record.get("close"))
        if close is None:
            continue
        volume = (to_float(record.get("vol")) or 0.0) * 100.0
        turnover_pct = volume / float_shares * 100.0 if float_shares else None
        change_pct = ((close / previous_close - 1.0) * 100.0) if previous_close else None
        rows.append(
            {
                "trade_date": row_date,
                "code": candidate["code"],
                "name": candidate.get("name", ""),
                "open": round_float(record.get("open")),
                "high": round_float(record.get("high")),
                "low": round_float(record.get("low")),
                "close": round_float(close),
                "volume": round(volume, 2),
                "amount": round_float(record.get("amount"), 2),
                "turnover_pct": round(turnover_pct, 4) if turnover_pct is not None else "",
                "change_pct": round(change_pct, 4) if change_pct is not None else "",
                "source": "mootdx",
            }
        )
        previous_close = close
    return rows


def infer_float_shares(candidate: dict[str, Any]) -> float | None:
    float_mcap = to_float(candidate.get("float_market_cap_yuan"))
    price = to_float(candidate.get("latest_price"))
    if float_mcap and price:
        return float_mcap / price
    return None


def normalize_code(value: str) -> str:
    digits = "".join(ch for ch in str(value) if ch.isdigit())
    return digits[-6:] if len(digits) >= 6 else ""


def to_float(value: Any) -> float | None:
    if value in (None, ""):
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def round_float(value: Any, digits: int = 4) -> float | str:
    number = to_float(value)
    if number is None:
        return ""
    return round(number, digits)


def write_csv(path: Path, fieldnames: list[str], rows: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8-sig") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)


if __name__ == "__main__":
    raise SystemExit(main())
