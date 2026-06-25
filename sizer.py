"""
engine/sizer.py — fractional Kelly position sizing

Kelly Criterion (plain English):
  "Bet a fraction of your bankroll proportional to your edge divided by your odds."
  If you have no edge, Kelly says bet $0. That's the honest answer.

Full Kelly is too aggressive for real trading — a bad streak can wipe you out.
We use FRACTIONAL Kelly: bet only 25% of what Kelly says (config.KELLY_FRACTION).
This cuts volatility dramatically at the cost of some theoretical return.

Formula (Kelly):
  f* = (p * b - q) / b
  where:
    p = probability of winning (win rate)
    q = 1 - p (probability of losing)
    b = average win / average loss (win/loss ratio)

Source: Kelly (1956), "A New Interpretation of Information Rate", Bell System Technical Journal.
We verified this formula is standard in quantitative finance literature.

Fractional Kelly: bet_fraction = f* * KELLY_FRACTION
"""

import logging
import config

log = logging.getLogger(__name__)


def kelly_fraction(win_rate: float, avg_win: float, avg_loss: float) -> float:
    """
    Returns the fraction of portfolio to bet, using fractional Kelly.

    Args:
        win_rate: e.g. 0.55 means 55% of trades were profitable
        avg_win:  average profit on winning trades (as a fraction, e.g. 0.03 = 3%)
        avg_loss: average loss on losing trades (as a fraction, e.g. 0.02 = 2%)
                  should be positive (magnitude only)

    Returns:
        fraction of portfolio to put into this trade (0.0 to 0.25 max)
    """
    if avg_loss <= 0 or win_rate <= 0 or avg_win <= 0:
        log.warning("Kelly: invalid inputs (win_rate=%.3f, avg_win=%.4f, avg_loss=%.4f) → bet 0",
                    win_rate, avg_win, avg_loss)
        return 0.0

    b = avg_win / avg_loss   # win/loss ratio
    p = win_rate
    q = 1.0 - p

    full_kelly = (p * b - q) / b

    if full_kelly <= 0:
        log.info("Kelly: no edge detected (full_kelly=%.4f) → bet 0", full_kelly)
        return 0.0

    fractional = full_kelly * config.KELLY_FRACTION

    # Hard cap: never put more than 20% of portfolio into a single position
    capped = min(fractional, 0.20)

    log.info(
        "Kelly: win_rate=%.2f, b=%.2f → full=%.4f, fractional=%.4f, capped=%.4f",
        win_rate, b, full_kelly, fractional, capped
    )
    return capped


def position_size(
    portfolio_value: float,
    price: float,
    win_rate: float,
    avg_win: float,
    avg_loss: float,
) -> float:
    """
    Returns the number of shares to buy.
    Will return 0 if Kelly says no edge.
    Will return 0 if can't afford even 1 share.

    Args:
        portfolio_value: total current portfolio value in $
        price:           current share price
        win_rate:        historical win rate for this strategy
        avg_win:         average win magnitude (fraction)
        avg_loss:        average loss magnitude (fraction, positive)

    Returns:
        number of shares (float — Alpaca supports fractional shares)
    """
    frac = kelly_fraction(win_rate, avg_win, avg_loss)

    if frac <= 0:
        return 0.0

    dollar_bet = portfolio_value * frac
    shares = dollar_bet / price

    # Minimum trade size: $10 (Alpaca allows fractional, but tiny trades waste fees)
    if dollar_bet < 10:
        log.info("Position too small ($%.2f) — skipping", dollar_bet)
        return 0.0

    log.info(
        "Size: $%.0f portfolio × %.4f Kelly = $%.2f → %.4f shares @ $%.2f",
        portfolio_value, frac, dollar_bet, shares, price
    )
    return round(shares, 4)
