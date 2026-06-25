# Alpaca Paper Trading Bot

Real prices. Fake money. Honest results.

## Setup (5 minutes)

### 1. Get Alpaca paper keys
- Go to https://alpaca.markets
- Top-left dropdown → **Paper Trading**
- Right sidebar → **API Keys** → Generate
- Copy both values

### 2. Install dependencies
```bash
pip install -r requirements.txt
```

### 3. Create your .env file
```bash
cp .env.template .env
```
Open `.env` and fill in your keys:
```
ALPACA_API_KEY=PKxxxxxxxxxxxxxxxxxx
ALPACA_SECRET_KEY=xxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx
```

### 4. Run the bot (in one terminal)
```bash
python bot.py
```

### 5. Open the dashboard (in a second terminal)
```bash
python dashboard/api.py
```
Then open: http://localhost:5000

---

## What the bot does

1. **Backtests** SMA crossover + RSI reversion on 2022–2024 data
2. **Keeps only** strategies that pass Sharpe ≥ 0.5 and win rate ≥ 45%
3. **Sizes positions** using fractional Kelly (25% of full Kelly)
4. **Checks drawdown** before every trade — halts at 10% from peak
5. **Resets** after a drawdown: closes all, waits 1 day, re-scores strategies

## File structure

```
alpaca-bot/
├── bot.py                    ← main loop (run this)
├── config.py                 ← all settings
├── requirements.txt
├── .env.template             ← copy to .env and fill keys
├── engine/
│   ├── broker.py             ← Alpaca connection, orders, price fetching
│   ├── sizer.py              ← fractional Kelly position sizing
│   └── risk.py               ← drawdown monitor and reset loop
├── strategies/
│   ├── sma_crossover.py      ← SMA 20/50 trend following
│   └── rsi_reversion.py      ← RSI 14 mean reversion
├── backtester/
│   └── backtest.py           ← scores strategies on real history
├── dashboard/
│   ├── api.py                ← Flask server (run separately)
│   └── static/index.html     ← browser UI
└── logs/                     ← all trade and state logs (auto-created)
```

## Honest risk disclosure

- These are simple, well-known strategies with no guaranteed edge
- SMA crossover lags and fails in choppy/sideways markets
- RSI reversion can "catch a falling knife" in strong downtrends
- Backtesting is not a guarantee — past performance ≠ future results
- Paper trading fills may be better than live trading fills
- Before switching to real money: run for at least 60 days on paper

## To switch to real money (NOT recommended without 60+ days paper trading)

1. Open `.env`
2. Replace paper keys with your live Alpaca keys
3. Change `ALPACA_BASE_URL` to `https://api.alpaca.markets`
4. Add `ALLOW_LIVE_TRADING=YES_I_KNOW`
5. The bot will warn you once more before trading

The code has a hard check in `config.py` that refuses to run against a live URL without that env var.
