#!/bin/zsh
cd "$(dirname "$0")/.."
python3 scripts/serve_market_cycle_dashboard.py --host 127.0.0.1 --port 8765 --open
