"""
bot.py — main trading loop

Run with: python bot.py

What happens:
  1. Connects to Alpaca paper trading
  2. Runs backtester to score strategies
  3. Only trades strategies that pass
  4. Every tick: check drawdown → check signals → size position → place order
  5. Logs everything — no silent failures

Tick interval: 60 seconds during market hours (configurable)
"""

import json
import logging
import os
import sys
import time
from datetime import datetime, timezone

# Make sure imports work from project root
sys.path.insert(0, os.path.dirname(__file__))

import config
from engine.broker import HonestBroker
from engine.risk import DrawdownMonitor
from engine.sizer import position_size
from backtester.backtest import Backtester
from strategies.sma_crossover import SMACrossover
from strategies.rsi_reversion import RSIReversion

from alpaca.data.historical import StockHistoricalDataClient
from alpaca.data.requests import StockBarsRequest
from alpaca.data.timeframe import TimeFrame
from datetime import timedelta

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    handlers=[
        logging.FileHandler("logs/bot.log"),
        logging.StreamHandler()
    ]
)
log = logging.getLogger(__name__)

TICK_SECONDS = 60   # how often to check signals


def get_bars(data_client, symbol: str, days: int = 100):
    """Fetch recent daily bars for signal generation."""
    end   = datetime.now(timezone.utc)
    start = end - timedelta(days=days + 10)   # buffer for weekends/holidays

    req = StockBarsRequest(
        symbol_or_symbols=symbol,
        timeframe=TimeFrame.Day,
        start=start,
        end=end,
    )
    bars = data_client.get_stock_bars(req)
    df   = bars.df

    if isinstance(df.index, pd.MultiIndex):
        df = df.loc[symbol].copy()

    import pandas as pd
    df = df.rename(columns={"close": "close"})
    return df.sort_index().tail(days)


def is_market_open(broker: HonestBroker) -> bool:
    """Check if the US market is currently open."""
    try:
        clock = broker.trading.get_clock()
        return clock.is_open
    except Exception as e:
        log.warning("Could not check market clock: %s", e)
        return False


def save_state(state: dict):
    """Save current bot state for the dashboard to read."""
    os.makedirs("logs", exist_ok=True)
    with open("logs/state.json", "w") as f:
        json.dump(state, f, indent=2, default=str)


def run():
    log.info("=" * 60)
    log.info("ALPACA PAPER TRADING BOT — STARTING")
    log.info("Paper trading: real prices, fake money. No real money at risk.")
    log.info("=" * 60)

    # ── Connect ──────────────────────────────────────────────────────────────
    broker  = HonestBroker()
    monitor = DrawdownMonitor()

    acct = broker.get_account()
    log.info("Connected. Portfolio: $%.2f | Cash: $%.2f",
             acct["portfolio_value"], acct["cash"])

    # ── Backtest ─────────────────────────────────────────────────────────────
    log.info("Running backtester to score strategies...")
    bt = Backtester()
    results = bt.run_all()

    # Build map of (strategy, symbol) → result for passing pairs
    approved = {
        k: v for k, v in results.items() if v["passes"]
    }

    if not approved:
        log.warning(
            "No strategies passed backtesting. "
            "Running in MONITOR-ONLY mode — no trades will be placed. "
            "This is honest: no edge = no bet."
        )

    # Build list of active (strategy, symbol, backtest_result) tuples
    active_strategies = []
    strategy_map = {
        "sma_crossover": SMACrossover(),
        "rsi_reversion": RSIReversion(),
    }
    for (strat_name, symbol), result in approved.items():
        active_strategies.append((
            strategy_map[strat_name],
            symbol,
            result
        ))
        log.info(
            "Approved: %s on %s | sharpe=%.2f | win_rate=%.2f",
            strat_name, symbol, result["sharpe"], result["win_rate"]
        )

    data_client = StockHistoricalDataClient(
        api_key=config.API_KEY,
        secret_key=config.SECRET_KEY,
    )

    # ── Main loop ─────────────────────────────────────────────────────────────
    log.info("Entering main loop. Tick every %ds.", TICK_SECONDS)

    import pandas as pd

    while True:
        try:
            tick_start = datetime.now(timezone.utc)

            # 1. Get current account state
            acct = broker.get_account()
            portfolio_value = acct["portfolio_value"]

            # 2. Drawdown check — MUST happen before any trade
            risk_status = monitor.check(portfolio_value)

            if risk_status["halt"]:
                if risk_status["reason"] == "drawdown":
                    monitor.trigger_reset(broker, portfolio_value)
                    # After reset, re-run backtest to find strategies that still work
                    log.info("Re-running backtest after reset...")
                    results   = bt.run_all()
                    approved  = {k: v for k, v in results.items() if v["passes"]}
                    active_strategies = []
                    for (sn, sym), res in approved.items():
                        active_strategies.append((strategy_map[sn], sym, res))

                log.info("HALTED: %s. Sleeping 5 minutes...", risk_status["message"])
                save_state({
                    "status":    "halted",
                    "reason":    risk_status.get("reason"),
                    "portfolio": portfolio_value,
                    "drawdown":  risk_status["drawdown"],
                    "timestamp": tick_start.isoformat(),
                    "risk":      monitor.get_status(),
                })
                time.sleep(300)
                continue

            # 3. Check if market is open
            if not is_market_open(broker):
                log.info("Market closed. Sleeping 60s...")
                save_state({
                    "status":    "market_closed",
                    "portfolio": portfolio_value,
                    "drawdown":  risk_status["drawdown"],
                    "timestamp": tick_start.isoformat(),
                    "risk":      monitor.get_status(),
                })
                time.sleep(60)
                continue

            # 4. Get current positions
            positions = broker.get_positions()
            held = {p["symbol"] for p in positions}

            # 5. Check signals for each approved strategy/symbol
            orders_placed = []
            for (strategy, symbol, bt_result) in active_strategies:
                try:
                    df = get_bars(data_client, symbol, days=100)
                    if len(df) < 60:
                        log.warning("Not enough bars for %s (%d). Skipping.", symbol, len(df))
                        continue

                    price  = broker.get_latest_price(symbol)
                    buy_signal  = strategy.should_buy(df)
                    sell_signal = strategy.should_sell(df)

                    if buy_signal and symbol not in held:
                        shares = position_size(
                            portfolio_value = portfolio_value,
                            price           = price,
                            win_rate        = bt_result["win_rate"],
                            avg_win         = bt_result["avg_win"],
                            avg_loss        = bt_result["avg_loss"],
                        )
                        if shares > 0:
                            order = broker.place_order(
                                symbol=symbol,
                                qty=shares,
                                side="buy",
                                reason=f"{strategy.name} buy signal",
                            )
                            if order:
                                orders_placed.append(order)

                    elif sell_signal and symbol in held:
                        broker.place_order(
                            symbol=symbol,
                            qty=next(p["qty"] for p in positions if p["symbol"] == symbol),
                            side="sell",
                            reason=f"{strategy.name} sell signal",
                        )

                except Exception as e:
                    log.error("Error processing %s/%s: %s", strategy.name, symbol, e)

            # 6. Save state for dashboard
            save_state({
                "status":           "running",
                "portfolio":        portfolio_value,
                "cash":             acct["cash"],
                "equity":           acct["equity"],
                "drawdown":         risk_status["drawdown"],
                "drawdown_peak":    risk_status.get("peak", monitor.peak_value),
                "positions":        positions,
                "orders_this_tick": orders_placed,
                "active_strategies": [
                    {
                        "strategy": s.name,
                        "symbol":   sym,
                        "sharpe":   res["sharpe"],
                        "win_rate": res["win_rate"],
                    }
                    for s, sym, res in active_strategies
                ],
                "risk":             monitor.get_status(),
                "timestamp":        tick_start.isoformat(),
            })

            elapsed = (datetime.now(timezone.utc) - tick_start).total_seconds()
            sleep   = max(0, TICK_SECONDS - elapsed)
            log.info(
                "Tick done in %.1fs | portfolio=$%.2f | drawdown=%.2f%% | sleeping %.1fs",
                elapsed, portfolio_value, risk_status["drawdown"], sleep
            )
            time.sleep(sleep)

        except KeyboardInterrupt:
            log.info("Bot stopped by user.")
            broker.close_all_positions(reason="user shutdown")
            break
        except Exception as e:
            log.error("Unexpected error in main loop: %s", e, exc_info=True)
            time.sleep(30)


if __name__ == "__main__":
    run()
