"""
engine/risk.py — drawdown monitor and reset loop

Drawdown (plain English):
  "How far have we fallen from our highest point?"
  If the bot peaked at $110,000 and is now at $99,000, drawdown = 10%.

When drawdown hits MAX_DRAWDOWN_PCT (default 10%):
  1. Close all positions immediately (no exceptions).
  2. Log exactly what happened.
  3. Enter cooldown period (1 trading day).
  4. Re-score all strategies on recent history.
  5. Restart with fresh sizing based on current strategy scores.

This is the safety valve. It runs EVERY tick, before any trade is considered.
"""

import json
import logging
from datetime import datetime, timezone

import config

log = logging.getLogger(__name__)


class DrawdownMonitor:
    """
    Tracks the high-water mark and current portfolio value.
    Triggers a halt + reset when drawdown limit is breached.
    """

    def __init__(self):
        self.peak_value   = config.STARTING_CASH
        self.reset_count  = 0
        self.in_cooldown  = False
        self.cooldown_until = None
        self._load_state()

    # ── State persistence ────────────────────────────────────────────────────

    def _state_path(self):
        return "logs/risk_state.json"

    def _load_state(self):
        try:
            with open(self._state_path()) as f:
                state = json.load(f)
                self.peak_value     = state.get("peak_value",   config.STARTING_CASH)
                self.reset_count    = state.get("reset_count",  0)
                self.in_cooldown    = state.get("in_cooldown",  False)
                self.cooldown_until = state.get("cooldown_until", None)
                log.info("Risk state loaded: peak=$%.2f, resets=%d", self.peak_value, self.reset_count)
        except FileNotFoundError:
            log.info("No existing risk state — starting fresh")

    def _save_state(self):
        import os
        os.makedirs("logs", exist_ok=True)
        with open(self._state_path(), "w") as f:
            json.dump({
                "peak_value":     self.peak_value,
                "reset_count":    self.reset_count,
                "in_cooldown":    self.in_cooldown,
                "cooldown_until": self.cooldown_until,
                "updated":        datetime.now(timezone.utc).isoformat(),
            }, f, indent=2)

    # ── Core check ───────────────────────────────────────────────────────────

    def check(self, current_value: float) -> dict:
        """
        Call this on every tick with the current portfolio value.
        Returns a status dict. If status["halt"] is True, stop trading immediately.

        The bot's main loop MUST check this before placing any order.
        """
        # Update high-water mark
        if current_value > self.peak_value:
            self.peak_value = current_value
            self._save_state()

        drawdown = (self.peak_value - current_value) / self.peak_value
        pct = drawdown * 100

        # Check cooldown
        if self.in_cooldown and self.cooldown_until:
            now = datetime.now(timezone.utc).isoformat()
            if now < self.cooldown_until:
                return {
                    "halt":     True,
                    "reason":   "cooldown",
                    "drawdown": pct,
                    "message":  f"In cooldown until {self.cooldown_until}",
                }
            else:
                # Cooldown over
                self.in_cooldown    = False
                self.cooldown_until = None
                self._save_state()
                log.info("Cooldown ended — resuming trading")

        # Check drawdown limit
        if drawdown >= config.MAX_DRAWDOWN_PCT:
            return {
                "halt":     True,
                "reason":   "drawdown",
                "drawdown": pct,
                "message":  (
                    f"Drawdown {pct:.1f}% hit limit {config.MAX_DRAWDOWN_PCT*100:.0f}%. "
                    "Closing all positions and entering cooldown."
                ),
            }

        return {
            "halt":     False,
            "drawdown": pct,
            "peak":     self.peak_value,
            "current":  current_value,
        }

    def trigger_reset(self, broker, current_value: float, reason: str = "drawdown") -> None:
        """
        Called when drawdown limit is breached.
        Closes everything, logs honestly, enters cooldown.
        """
        from datetime import timedelta

        self.reset_count += 1
        log.warning(
            "=== DRAWDOWN RESET #%d === | portfolio=$%.2f | peak=$%.2f | "
            "loss=$%.2f | reason=%s",
            self.reset_count, current_value, self.peak_value,
            self.peak_value - current_value, reason
        )

        # Close everything — no exceptions
        broker.close_all_positions(reason=reason)

        # Set 1-day cooldown
        from datetime import timedelta
        cooldown_end = (
            datetime.now(timezone.utc) + timedelta(days=1)
        ).isoformat()

        self.in_cooldown    = True
        self.cooldown_until = cooldown_end

        # Log the reset event
        import os
        os.makedirs("logs", exist_ok=True)
        with open("logs/resets.jsonl", "a") as f:
            json.dump({
                "reset_number":  self.reset_count,
                "portfolio":     current_value,
                "peak":          self.peak_value,
                "loss_dollars":  round(self.peak_value - current_value, 2),
                "loss_pct":      round((self.peak_value - current_value) / self.peak_value * 100, 2),
                "reason":        reason,
                "cooldown_until": cooldown_end,
                "timestamp":     datetime.now(timezone.utc).isoformat(),
            }, f)
            f.write("\n")

        # After reset, new peak is current value (don't carry forward the old peak)
        self.peak_value = current_value
        self._save_state()
        log.warning("Cooldown until %s. Will re-score strategies on resume.", cooldown_end)

    def get_status(self) -> dict:
        return {
            "peak_value":     self.peak_value,
            "reset_count":    self.reset_count,
            "in_cooldown":    self.in_cooldown,
            "cooldown_until": self.cooldown_until,
        }
