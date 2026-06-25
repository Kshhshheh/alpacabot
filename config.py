"""
config.py — loads all settings from .env
Every value the bot uses lives here. Change .env, not this file.
"""
import os
from dotenv import load_dotenv

load_dotenv()

# ── Alpaca credentials ──────────────────────────────────────────────────────
API_KEY    = os.getenv("ALPACA_API_KEY",    "")
SECRET_KEY = os.getenv("ALPACA_SECRET_KEY", "")
BASE_URL   = os.getenv("ALPACA_BASE_URL",   "https://paper-api.alpaca.markets")

# Safety check: refuse to run against live URL without explicit override
if "paper" not in BASE_URL and os.getenv("ALLOW_LIVE_TRADING") != "YES_I_KNOW":
    raise RuntimeError(
        "BASE_URL looks like a live endpoint. "
        "Set ALLOW_LIVE_TRADING=YES_I_KNOW to confirm, or keep ALPACA_BASE_URL "
        "as https://paper-api.alpaca.markets"
    )

# ── Paper trading settings ──────────────────────────────────────────────────
STARTING_CASH     = float(os.getenv("STARTING_CASH",     "100000"))
MAX_DRAWDOWN_PCT  = float(os.getenv("MAX_DRAWDOWN_PCT",  "0.10"))   # 10% = halt & reset
KELLY_FRACTION    = float(os.getenv("KELLY_FRACTION",    "0.25"))   # use 25% of Kelly bet

# ── Stocks to trade ─────────────────────────────────────────────────────────
# Plain, liquid US large-caps — easy to price honestly, wide bid/ask = less slippage error
WATCHLIST = ["AAPL", "MSFT", "GOOGL", "AMZN", "NVDA"]

# ── Slippage model ──────────────────────────────────────────────────────────
# 0.05% per side = conservative estimate for large-cap market orders
# Source: academic consensus for retail market orders on liquid stocks
# We can't verify exact Alpaca fill slippage without live data, so we're
# honest about this being an estimate — flag it in the dashboard.
SLIPPAGE_PCT = 0.0005   # 0.05% per side

# ── Strategy parameters ─────────────────────────────────────────────────────
SMA_SHORT  = 20   # short moving average window (days)
SMA_LONG   = 50   # long  moving average window (days)
RSI_PERIOD = 14   # RSI lookback (days) — standard per Wilder 1978
RSI_OVERSOLD   = 30   # buy signal threshold
RSI_OVERBOUGHT = 70   # sell signal threshold

# ── Backtester settings ─────────────────────────────────────────────────────
BACKTEST_START = "2022-01-01"
BACKTEST_END   = "2024-12-31"
MIN_SHARPE     = 0.5    # strategy must beat this Sharpe to be kept
MIN_WIN_RATE   = 0.45   # must win at least 45% of trades

# ── Dashboard ───────────────────────────────────────────────────────────────
DASHBOARD_PORT = 5000
