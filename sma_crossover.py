"""
strategies/sma_crossover.py — Simple Moving Average crossover

Plain English:
  "Buy when the short average crosses above the long average (uptrend starting).
   Sell when it crosses below (downtrend starting)."

Honest caveat:
  SMA crossover is a well-known trend-following signal. Academic research shows
  it has historically worked in trending markets but fails in sideways/choppy
  markets — which is common. The backtester will score it honestly.
  If it doesn't pass the Sharpe threshold, we don't use it.

Signal logic:
  BUY  if SMA(20) crosses ABOVE SMA(50) — "golden cross"
  SELL if SMA(20) crosses BELOW SMA(50) — "death cross"
"""

import pandas as pd
import config


class SMACrossover:
    name = "sma_crossover"
    description = "SMA 20/50 crossover — trend following"

    def __init__(self, short=None, long_=None):
        self.short = short or config.SMA_SHORT   # 20
        self.long  = long_  or config.SMA_LONG   # 50

    def generate_signals(self, df: pd.DataFrame) -> pd.DataFrame:
        """
        Args:
            df: DataFrame with a 'close' column, date-indexed, sorted ascending.

        Returns:
            df with added columns:
              sma_short, sma_long, signal (1=buy, -1=sell, 0=hold)
        """
        df = df.copy()
        df["sma_short"] = df["close"].rolling(self.short).mean()
        df["sma_long"]  = df["close"].rolling(self.long).mean()

        # 1 when short > long, -1 when short < long
        df["regime"] = 0
        df.loc[df["sma_short"] > df["sma_long"], "regime"] = 1
        df.loc[df["sma_short"] < df["sma_long"], "regime"] = -1

        # Signal fires only on the crossover (change), not while in regime
        df["signal"] = df["regime"].diff().clip(-1, 1).fillna(0).astype(int)

        return df

    def should_buy(self, df: pd.DataFrame) -> bool:
        """Returns True if the latest bar is a buy signal."""
        signals = self.generate_signals(df)
        return int(signals["signal"].iloc[-1]) == 1

    def should_sell(self, df: pd.DataFrame) -> bool:
        """Returns True if the latest bar is a sell signal."""
        signals = self.generate_signals(df)
        return int(signals["signal"].iloc[-1]) == -1
