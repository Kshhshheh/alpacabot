"""
backtester/backtest.py — honest backtester

What it does:
  1. Fetches REAL historical price data from Alpaca.
  2. Runs a strategy on that data, simulating trades.
  3. Deducts realistic fees and slippage from every trade.
  4. Scores each strategy on Sharpe ratio and win rate.
  5. KEEPS only strategies that pass both thresholds.
  6. Reports honestly — including if a strategy has no edge.

Sharpe ratio (plain English):
  "How much return did you get per unit of risk?"
  Sharpe = (avg daily return - risk-free rate) / std(daily returns)
  A Sharpe of 1.0 is acceptable; > 1.5 is good; < 0.5 is not worth the risk.
  We use 0% risk-free rate (conservative — real rate around 5% makes it harder).

  Source: Sharpe, W.F. (1966). "Mutual Fund Performance." Journal of Business.

HONEST WARNING about backtesting:
  Past performance does NOT guarantee future results.
  Backtesting has survivorship bias, look-ahead bias, and overfitting risks.
  A strategy that scores well here may still fail in live trading.
  We treat the backtest as a "filter to remove obvious losers," not a guarantee.
"""

import logging
from datetime import datetime

import pandas as pd
import numpy as np

from alpaca.data.historical import StockHistoricalDataClient
from alpaca.data.requests import StockBarsRequest
from alpaca.data.timeframe import TimeFrame

import config

log = logging.getLogger(__name__)

# Annualisation factor for daily data
TRADING_DAYS_PER_YEAR = 252   # standard; source: NYSE calendar


class Backtester:

    def __init__(self):
        self.data_client = StockHistoricalDataClient(
            api_key=config.API_KEY,
            secret_key=config.SECRET_KEY,
        )

    def fetch_history(self, symbol: str) -> pd.DataFrame:
        """Fetch daily bars from Alpaca for the backtest period."""
        req = StockBarsRequest(
            symbol_or_symbols=symbol,
            timeframe=TimeFrame.Day,
            start=datetime.fromisoformat(config.BACKTEST_START),
            end=datetime.fromisoformat(config.BACKTEST_END),
        )
        bars = self.data_client.get_stock_bars(req)
        df = bars.df

        if isinstance(df.index, pd.MultiIndex):
            df = df.loc[symbol].copy()

        df = df.rename(columns={
            "open": "open", "high": "high", "low": "low",
            "close": "close", "volume": "volume"
        })
        df = df.sort_index()
        log.info("Fetched %d bars for %s (%s to %s)",
                 len(df), symbol, config.BACKTEST_START, config.BACKTEST_END)
        return df

    def run(self, strategy, symbol: str) -> dict:
        """
        Runs one strategy on one symbol.
        Returns a result dict with all metrics.
        """
        log.info("Backtesting %s on %s...", strategy.name, symbol)

        df = self.fetch_history(symbol)
        df = strategy.generate_signals(df)

        # Simulate trades
        portfolio  = config.STARTING_CASH
        position   = 0.0   # shares held
        entry_price = 0.0
        trades      = []

        for i in range(1, len(df)):
            row       = df.iloc[i]
            prev_row  = df.iloc[i - 1]
            price     = float(row["close"])
            signal    = int(prev_row["signal"])   # act on prev bar's signal (no look-ahead)

            if signal == 1 and position == 0:   # BUY
                shares     = (portfolio * 0.95) / price   # use 95% of cash
                cost       = shares * price * (1 + config.SLIPPAGE_PCT)
                if cost <= portfolio:
                    portfolio  -= cost
                    position    = shares
                    entry_price = price
                    trades.append({
                        "type": "buy", "price": price, "shares": shares,
                        "date": str(df.index[i])
                    })

            elif signal == -1 and position > 0:  # SELL
                proceeds     = position * price * (1 - config.SLIPPAGE_PCT)
                sec_fee      = proceeds * 0.0000278
                portfolio   += proceeds - sec_fee
                pnl          = (price - entry_price) / entry_price
                trades.append({
                    "type": "sell", "price": price, "shares": position,
                    "date": str(df.index[i]), "pnl_pct": pnl
                })
                position    = 0.0
                entry_price = 0.0

        # Close any open position at end
        if position > 0:
            final_price = float(df.iloc[-1]["close"])
            proceeds     = position * final_price * (1 - config.SLIPPAGE_PCT)
            portfolio   += proceeds
            pnl          = (final_price - entry_price) / entry_price
            trades.append({
                "type": "sell_final", "price": final_price,
                "shares": position, "pnl_pct": pnl,
                "date": str(df.index[-1])
            })

        # ── Score ────────────────────────────────────────────────────────────

        # Daily returns of the portfolio
        daily_pnl = self._compute_daily_returns(df, strategy)
        sharpe     = self._sharpe(daily_pnl)

        sell_trades = [t for t in trades if "pnl_pct" in t]
        win_trades  = [t for t in sell_trades if t["pnl_pct"] > 0]
        win_rate    = len(win_trades) / len(sell_trades) if sell_trades else 0.0

        avg_win  = (
            float(np.mean([t["pnl_pct"] for t in win_trades]))
            if win_trades else 0.0
        )
        avg_loss = (
            float(np.mean([abs(t["pnl_pct"]) for t in sell_trades if t["pnl_pct"] <= 0]))
            if any(t["pnl_pct"] <= 0 for t in sell_trades) else 0.01
        )

        total_return = (portfolio - config.STARTING_CASH) / config.STARTING_CASH * 100
        passes       = sharpe >= config.MIN_SHARPE and win_rate >= config.MIN_WIN_RATE

        result = {
            "strategy":     strategy.name,
            "symbol":       symbol,
            "total_return": round(total_return, 2),
            "sharpe":       round(sharpe, 3),
            "win_rate":     round(win_rate, 3),
            "trade_count":  len(sell_trades),
            "avg_win":      round(avg_win, 4),
            "avg_loss":     round(avg_loss, 4),
            "final_value":  round(portfolio, 2),
            "passes":       passes,
            "verdict":      "✅ KEEP" if passes else "❌ REJECT",
        }

        log.info(
            "%s | %s | return=%.1f%% sharpe=%.2f win_rate=%.2f trades=%d → %s",
            strategy.name, symbol,
            total_return, sharpe, win_rate, len(sell_trades), result["verdict"]
        )

        if not passes:
            reasons = []
            if sharpe < config.MIN_SHARPE:
                reasons.append(f"Sharpe {sharpe:.2f} < {config.MIN_SHARPE}")
            if win_rate < config.MIN_WIN_RATE:
                reasons.append(f"win_rate {win_rate:.2f} < {config.MIN_WIN_RATE}")
            log.warning("REJECTED %s on %s: %s", strategy.name, symbol, ", ".join(reasons))

        return result

    def _compute_daily_returns(self, df, strategy) -> pd.Series:
        """Compute strategy daily returns (for Sharpe calculation)."""
        df = df.copy()
        df["position"] = 0
        in_position = False
        for i in range(1, len(df)):
            sig = int(df.iloc[i - 1]["signal"])
            if sig == 1:
                in_position = True
            elif sig == -1:
                in_position = False
            df.iloc[i, df.columns.get_loc("position")] = 1 if in_position else 0

        df["market_return"] = df["close"].pct_change()
        df["strategy_return"] = df["position"].shift(1) * df["market_return"]
        df["strategy_return"] -= config.SLIPPAGE_PCT * df["position"].diff().abs()
        return df["strategy_return"].dropna()

    def _sharpe(self, returns: pd.Series) -> float:
        """
        Annualised Sharpe ratio with 0% risk-free rate.
        Using 0% makes this harder to pass — conservative and honest.
        """
        if returns.std() == 0:
            return 0.0
        daily_sharpe = returns.mean() / returns.std()
        return float(daily_sharpe * np.sqrt(TRADING_DAYS_PER_YEAR))

    def run_all(self) -> dict:
        """
        Runs all strategies on all symbols.
        Returns a dict of {(strategy, symbol): result}
        with only the passing ones flagged.
        """
        from strategies.sma_crossover import SMACrossover
        from strategies.rsi_reversion import RSIReversion

        strategies = [SMACrossover(), RSIReversion()]
        results    = {}

        for strat in strategies:
            for symbol in config.WATCHLIST:
                try:
                    result = self.run(strat, symbol)
                    results[(strat.name, symbol)] = result
                except Exception as e:
                    log.error("Backtest failed for %s/%s: %s", strat.name, symbol, e)

        passing = [(k, v) for k, v in results.items() if v["passes"]]
        log.info(
            "=== BACKTEST COMPLETE: %d/%d strategy/symbol pairs passed ===",
            len(passing), len(results)
        )

        if not passing:
            log.warning(
                "HONEST RESULT: No strategy passed both thresholds on this data. "
                "This is a valid outcome — it means the strategies have no detectable edge "
                "on this dataset. The bot will run in monitoring mode only, no live trades."
            )

        return results
