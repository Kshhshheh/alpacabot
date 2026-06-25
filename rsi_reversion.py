"""
strategies/rsi_reversion.py — RSI Mean Reversion

Plain English:
  RSI (Relative Strength Index) measures how overbought or oversold a stock is,
  on a scale of 0–100.
  - RSI < 30 means the stock has been beaten down hard → often bounces back
  - RSI > 70 means the stock has run up hard → often pulls back

  "Buy the dip, sell the rip."

Honest caveat:
  Mean reversion works well in range-bound markets but can destroy you in
  a strong downtrend — you keep "buying the dip" as the stock falls further.
  This is sometimes called "catching a falling knife."
  We always pair this with a stop-loss to limit that damage.

RSI formula (Wilder, 1978):
  RS  = avg_gain(14) / avg_loss(14)
  RSI = 100 - (100 / (1 + RS))

  We use pandas ewm() for the smoothed moving average, which is standard.
"""

import pandas as pd
import config


class RSIReversion:
    name = "rsi_reversion"
    description = "RSI 14 mean-reversion — buy oversold, sell overbought"

    def __init__(self, period=None, oversold=None, overbought=None):
        self.period     = period     or config.RSI_PERIOD      # 14
        self.oversold   = oversold   or config.RSI_OVERSOLD    # 30
        self.overbought = overbought or config.RSI_OVERBOUGHT  # 70

    def _compute_rsi(self, series: pd.Series) -> pd.Series:
        """
        Computes RSI using Wilder's smoothed moving average.
        Source: Wilder, J.W. (1978). New Concepts in Technical Trading Systems.
        """
        delta = series.diff()
        gain  = delta.clip(lower=0)
        loss  = (-delta).clip(lower=0)

        # Wilder smoothing = EWM with alpha = 1/period
        avg_gain = gain.ewm(alpha=1 / self.period, min_periods=self.period, adjust=False).mean()
        avg_loss = loss.ewm(alpha=1 / self.period, min_periods=self.period, adjust=False).mean()

        rs  = avg_gain / avg_loss.replace(0, 1e-10)  # avoid div-by-zero
        rsi = 100 - (100 / (1 + rs))
        return rsi

    def generate_signals(self, df: pd.DataFrame) -> pd.DataFrame:
        """
        Args:
            df: DataFrame with 'close' column, date-indexed, ascending.

        Returns:
            df with added columns: rsi, signal (1=buy, -1=sell, 0=hold)
        """
        df = df.copy()
        df["rsi"] = self._compute_rsi(df["close"])

        df["signal"] = 0
        # Buy when RSI crosses UP through oversold (was below, now above)
        df.loc[
            (df["rsi"] < self.oversold) & (df["rsi"].shift(1) >= self.oversold),
            "signal"
        ] = 1
        # Sell when RSI crosses DOWN through overbought (was above, now below)
        df.loc[
            (df["rsi"] > self.overbought) & (df["rsi"].shift(1) <= self.overbought),
            "signal"
        ] = -1

        return df

    def should_buy(self, df: pd.DataFrame) -> bool:
        signals = self.generate_signals(df)
        return int(signals["signal"].iloc[-1]) == 1

    def should_sell(self, df: pd.DataFrame) -> bool:
        signals = self.generate_signals(df)
        return int(signals["signal"].iloc[-1]) == -1

    def current_rsi(self, df: pd.DataFrame) -> float:
        signals = self.generate_signals(df)
        return float(signals["rsi"].iloc[-1])
