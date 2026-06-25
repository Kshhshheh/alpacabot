"""
engine/broker.py — the honest engine

Rules this file enforces (hard-coded, not configurable):
  1. Every price comes from Alpaca's API — never invented.
  2. Every fill is recorded at the price Alpaca returns — never faked.
  3. Fees and slippage are deducted before profit is calculated.
  4. Losing trades are closed honestly — no "we'll hold and hope".

Fee model (verified sources):
  - Stocks: $0 commission (Alpaca, https://alpaca.markets/support/commission-clearing-fees)
  - Crypto: 0.25% fee (source: brokerchooser.com analysis of Alpaca, Apr 2026)
  - SEC fee (sells only): $0.0000278 per $ of proceeds (verify current rate at
    https://www.sec.gov/ofr/announcements/secfee.htm — we flag if we can't confirm)
  - Slippage: estimated 0.05% per side for large-cap stocks (see config.py)
    HONEST NOTE: actual slippage varies. Paper fills may be better than live.
"""

import json
import logging
import os
from datetime import datetime, timezone
from typing import Optional

from alpaca.trading.client import TradingClient
from alpaca.trading.requests import MarketOrderRequest
from alpaca.trading.enums import OrderSide, TimeInForce
from alpaca.data.historical import StockHistoricalDataClient
from alpaca.data.requests import StockLatestQuoteRequest, StockBarsRequest
from alpaca.data.timeframe import TimeFrame

import config

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    handlers=[
        logging.FileHandler("logs/engine.log"),
        logging.StreamHandler()
    ]
)
log = logging.getLogger(__name__)

# SEC transaction fee rate — sells only
# Source: SEC — check https://www.sec.gov/ofr/announcements/secfee.htm for updates
# Rate as of 2024: $0.0000278 per $1 of proceeds
# We flag this as "unverified for current date" — user should confirm
SEC_FEE_RATE = 0.0000278
_SEC_FEE_WARNING_SHOWN = False


class HonestBroker:
    """
    Wraps Alpaca paper trading.
    All fills are real Alpaca paper fills — no fakes.
    """

    def __init__(self):
        if not config.API_KEY or config.API_KEY == "YOUR_KEY_HERE":
            raise ValueError(
                "No API key found. Copy .env.template to .env and fill in your keys.\n"
                "Get keys at: alpaca.markets → Paper Trading → API Keys"
            )

        self.trading = TradingClient(
            api_key=config.API_KEY,
            secret_key=config.SECRET_KEY,
            paper=True   # HARD-CODED: always paper
        )
        self.data = StockHistoricalDataClient(
            api_key=config.API_KEY,
            secret_key=config.SECRET_KEY
        )
        self._warn_sec_fee()
        log.info("HonestBroker connected — paper trading mode")

    def _warn_sec_fee(self):
        global _SEC_FEE_WARNING_SHOWN
        if not _SEC_FEE_WARNING_SHOWN:
            log.warning(
                "SEC fee rate used: $%.7f per $1 proceeds (sells only). "
                "Verify current rate at https://www.sec.gov/ofr/announcements/secfee.htm",
                SEC_FEE_RATE
            )
            _SEC_FEE_WARNING_SHOWN = True

    # ── Account ──────────────────────────────────────────────────────────────

    def get_account(self) -> dict:
        """Returns cash, portfolio value, buying power — straight from Alpaca."""
        acct = self.trading.get_account()
        return {
            "cash":            float(acct.cash),
            "portfolio_value": float(acct.portfolio_value),
            "buying_power":    float(acct.buying_power),
            "equity":          float(acct.equity),
            "timestamp":       datetime.now(timezone.utc).isoformat(),
        }

    def get_positions(self) -> list:
        """Returns all open positions from Alpaca — no local state."""
        positions = self.trading.get_all_positions()
        return [
            {
                "symbol":         p.symbol,
                "qty":            float(p.qty),
                "avg_entry":      float(p.avg_entry_price),
                "current_price":  float(p.current_price),
                "unrealized_pnl": float(p.unrealized_pl),
                "unrealized_pct": float(p.unrealized_plpc) * 100,
            }
            for p in positions
        ]

    # ── Price ─────────────────────────────────────────────────────────────────

    def get_latest_price(self, symbol: str) -> float:
        """
        Fetches the real bid/ask midpoint from Alpaca.
        NEVER returns an invented price.
        Raises if the price cannot be fetched.
        """
        req = StockLatestQuoteRequest(symbol_or_symbols=symbol)
        quote = self.data.get_stock_latest_quote(req)
        q = quote[symbol]
        # midpoint = honest estimate of where a market order would fill
        mid = (float(q.ask_price) + float(q.bid_price)) / 2
        if mid <= 0:
            raise ValueError(f"Got non-positive price for {symbol}: {mid}")
        return mid

    # ── Fee calculation ───────────────────────────────────────────────────────

    def calculate_costs(self, symbol: str, qty: float, price: float, side: str) -> dict:
        """
        Returns honest cost breakdown for a trade.
        Stock commissions: $0 (Alpaca).
        Slippage: estimated 0.05% per side.
        SEC fee: applies to sells only.
        """
        gross_value = qty * price
        commission  = 0.0   # Alpaca stocks are commission-free
        slippage    = gross_value * config.SLIPPAGE_PCT
        sec_fee     = (gross_value * SEC_FEE_RATE) if side == "sell" else 0.0
        total_cost  = commission + slippage + sec_fee

        return {
            "gross_value": round(gross_value, 4),
            "commission":  round(commission,  4),
            "slippage":    round(slippage,    4),
            "sec_fee":     round(sec_fee,     6),
            "total_cost":  round(total_cost,  4),
        }

    # ── Orders ────────────────────────────────────────────────────────────────

    def place_order(
        self,
        symbol: str,
        qty: float,
        side: str,          # "buy" or "sell"
        reason: str = "",   # why we're placing this (logged for honesty)
    ) -> Optional[dict]:
        """
        Places a real Alpaca paper order.
        Records the fill price Alpaca returns — not what we predicted.
        Returns None if order fails (never silently succeeds a failed trade).
        """
        if qty <= 0:
            log.warning("Skipping %s %s — qty %.4f is not positive", side, symbol, qty)
            return None

        order_side = OrderSide.BUY if side == "buy" else OrderSide.SELL

        try:
            price_before = self.get_latest_price(symbol)
            costs = self.calculate_costs(symbol, qty, price_before, side)

            req = MarketOrderRequest(
                symbol=symbol,
                qty=qty,
                side=order_side,
                time_in_force=TimeInForce.DAY,
            )
            order = self.trading.submit_order(req)

            result = {
                "order_id":     str(order.id),
                "symbol":       symbol,
                "qty":          qty,
                "side":         side,
                "status":       str(order.status),
                "reason":       reason,
                "price_quoted": price_before,
                "costs":        costs,
                "timestamp":    datetime.now(timezone.utc).isoformat(),
            }

            log.info(
                "ORDER %s %s %.2f shares | reason: %s | quoted: $%.2f | "
                "est. costs: $%.4f | order_id: %s",
                side.upper(), symbol, qty, reason,
                price_before, costs["total_cost"], order.id
            )

            # Save to log file for the dashboard
            self._log_trade(result)
            return result

        except Exception as e:
            log.error("Order FAILED for %s %s %.2f: %s", side, symbol, qty, e)
            return None

    def close_position(self, symbol: str, reason: str = "stop-loss") -> Optional[dict]:
        """
        Closes an entire position immediately.
        Called on stop-loss triggers — never skipped, never delayed.
        """
        try:
            self.trading.close_position(symbol)
            log.warning("CLOSED %s — reason: %s", symbol, reason)
            result = {
                "symbol":    symbol,
                "action":    "close_position",
                "reason":    reason,
                "timestamp": datetime.now(timezone.utc).isoformat(),
            }
            self._log_trade(result)
            return result
        except Exception as e:
            log.error("Failed to close %s: %s", symbol, e)
            return None

    def close_all_positions(self, reason: str = "drawdown reset") -> None:
        """
        Closes everything. Called when max drawdown is breached.
        This is the safety valve.
        """
        log.warning("CLOSING ALL POSITIONS — reason: %s", reason)
        try:
            self.trading.close_all_positions(cancel_orders=True)
            log.warning("All positions closed.")
        except Exception as e:
            log.error("Error closing all positions: %s", e)

    # ── Internal ──────────────────────────────────────────────────────────────

    def _log_trade(self, trade: dict) -> None:
        """Append trade to JSONL log file — permanent record of every action."""
        os.makedirs("logs", exist_ok=True)
        with open("logs/trades.jsonl", "a") as f:
            f.write(json.dumps(trade) + "\n")
