# OlympTrade Algorithmic Trading Bot

<p align="center">
  <img src="https://img.shields.io/badge/Python-3.10%2B-blue?logo=python&logoColor=white" alt="Python Version">
  <img src="https://img.shields.io/badge/License-MIT-green.svg" alt="License">
  <img src="https://img.shields.io/badge/Platform-OlympTrade%20FTT-orange" alt="Platform">
  <img src="https://img.shields.io/badge/Strategy-Triple--Confirm%20Trend%20Following-blue" alt="Strategy">
  <img src="https://img.shields.io/badge/Risk-Kelly%20Criterion%20%2B%20Circuit%20Breakers-red" alt="Risk">
  <img src="https://img.shields.io/badge/Backtesting-Walk--Forward-blueviolet" alt="Backtesting">
  <br>
  <img src="https://img.shields.io/github/last-commit/PwnedBytes0x1/olymptrade-bot" alt="Last Commit">
  <img src="https://img.shields.io/github/issues/PwnedBytes0x1/olymptrade-bot" alt="Issues">
  <img src="https://img.shields.io/github/stars/PwnedBytes0x1/olymptrade-bot" alt="Stars">
</p>

---

## 🎯 Strategy: Triple-Confirm Trend Following

A research-backed strategy requiring **all three conditions** to align within a **5-candle window** (25 minutes on 5m timeframe).

| # | Component | Indicator | Trigger Condition | Window |
|---|-----------|-----------|-------------------|--------|
| 1️⃣ | **Trend** | EMA(7) / EMA(26) | EMA7 crosses **above** EMA26 + Price > EMA7 | 5 candles |
| 2️⃣ | **Momentum** | RSI(14) | RSI crosses **50 from below**, stays in neutral zone (30–70) | 5 candles |
| 3️⃣ | **Confirmation** | MACD(7,26,9) | Histogram turns **positive** (bullish momentum) | 5 candles |

| Parameter | Value | Notes |
|-----------|-------|-------|
| **Timeframe** | 5-minute candles | 300 seconds |
| **Trade Duration** | 5 minutes (1 candle) | Fixed Time Trading (FTT) |
| **Assets** | EURUSD, GBPUSD, USDJPY, AUDUSD, USDCAD | Major forex pairs |
| **Sessions** | London 08–12 UTC · NY Overlap 13–17 UTC | High liquidity windows |

---

## 📊 Risk Management Framework

| Control | Setting | Rationale |
|---------|---------|-----------|
| **Max Risk / Trade** | 2% | Survives 10+ consecutive losses |
| **Position Sizing** | Quarter-Kelly (25%) | Optimizes growth vs. volatility |
| **Daily Loss Limit** | 5% | Circuit breaker — stops trading |
| **Consecutive Losses** | 3 → 50% size reduction | Adaptive protection |
| **Max Daily Trades** | 30 | Prevents overtrading |
| **Max Concurrent** | 3 | Limits correlation risk |

### 📐 Kelly Criterion Math (95% Payout)

| Metric | Value |
|--------|-------|
| Break-even Win Rate | **51.28%** |
| Target Win Rate | **55%** |
| Full Kelly Fraction | 7.63% |
| **Quarter-Kelly (Used)** | **1.91%** |
| Expected Value / Trade | **+0.14%** of capital |

> **Formula**: `f* = (p × b − q) / b` where `p=0.55`, `q=0.45`, `b=0.95` → `f* = 0.0763` → Quarter-Kelly = `0.0191`

---

## 🏗️ Project Architecture

```text
olymptrade-bot/
├── 📁 config/                 # Typed YAML configuration
│   ├── config.yaml            # Main config (strategy, risk, assets, sessions)
│   └── __init__.py            # Config loader with env overrides
├── 📁 risk/                   # Risk engine (Kelly + Circuit Breakers)
│   └── risk_manager.py        # Position sizing, daily limits, drawdown
├── 📁 strategy/               # Triple-Confirm Strategy
│   └── strategy.py            # EMA + RSI + MACD alignment logic
├── 📁 execution/              # Trade execution & OlympTrade API
│   └── trade_executor.py      # WebSocket, order lifecycle, reconnection
├── 📁 trade_logging/          # Structured logging (CSV + JSON)
│   └── trade_logger.py        # Trades, signals, equity, events
├── 📁 backtest/               # Historical validation engine
│   └── backtester.py          # Walk-forward, metrics, optimization
├── 📁 data/                   # Generated: trades, signals, equity, logs
├── 📁 logs/                   # Application logs (rotating)
├── main.py                    # Main orchestrator (WebSocket, loops, shutdown)
├── run_demo.py                # Paper trading with synthetic data
├── requirements.txt           # numpy, pyyaml, websockets, aiohttp
├── config.yaml                # Default configuration
└── README.md                  # This file
```

---

## 🚀 Quick Start

### Prerequisites
- **Python 3.10+**
- OlympTrade account with **Fixed Time Trading** access
- Chrome/Firefox DevTools (for token extraction)

### 1️⃣ Install Dependencies
```bash
git clone https://github.com/PwnedBytes0x1/olymptrade-bot.git
cd olymptrade-bot
pip install -r requirements.txt
```

### 2️⃣ Get Your Access Token
1. Log into **OlympTrade** in Chrome/Firefox
2. Open **DevTools (F12)** → **Network** tab → **WS** (WebSocket) filter
3. Refresh page, find connection to `wss://ws.olymptrade.com`
4. Click the WebSocket → **Headers** → copy `Cookie: access_token=...`
5. Extract the token value

### 3️⃣ Configure
```bash
cp config.yaml config.local.yaml
# Edit config.local.yaml and add your access_token
# OR export as environment variable:
export OLYMPTRADE_TOKEN="your_token_here"
```

### 4️⃣ Run Demo (Paper Trading)
```bash
python run_demo.py
```
Generates synthetic candles, runs strategy, logs signals — **no real trades**.

### 5️⃣ Run Live Bot
```bash
python main.py
```
- Connects to OlympTrade WebSocket
- Streams 5m candles for configured pairs
- Executes FTT trades per strategy
- Logs all trades, signals, equity curve to `data/`

---

## 📈 Backtesting & Optimization

```python
from backtest.backtester import BacktestEngine, WalkForwardOptimizer
from strategy.strategy import TripleConfirmStrategy

# Load historical 5m candles (CSV: timestamp,open,high,low,close,volume)
candles = load_candles_from_csv("data/EURUSD_5m.csv")

# Single backtest
engine = BacktestEngine(initial_capital=10000)
result = engine.run(candles, "EURUSD")

print(f"""
📊 BACKTEST RESULTS — EURUSD 5m
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
Win Rate:       {result.win_rate:.1%}
Total Trades:   {result.total_trades}
Expectancy:     ${result.expectancy:.2f}/trade
Max Drawdown:   {result.max_drawdown:.1%}
Sharpe Ratio:   {result.sharpe_ratio:.2f}
Profit Factor:  {result.profit_factor:.2f}
Final Equity:   ${result.final_equity:,.2f}
""")

# Walk-forward optimization (prevents overfitting)
optimizer = WalkForwardOptimizer(
    train_window=252,   # ~1 year
    test_window=63,     # ~1 quarter
    step=21             # ~1 month
)
best_params = optimizer.optimize(candles, {
    'ema_fast': [5, 7, 10],
    'ema_slow': [20, 26, 30],
    'rsi_period': [10, 14, 20],
    'macd_fast': [5, 7, 10],
    'macd_slow': [20, 26, 30],
})
print(f"Best params: {best_params}")
```

### 📊 Output Files (in `data/`)
| File | Description |
|------|-------------|
| `trades_YYYY-MM-DD.csv` | All executed trades with P&L |
| `signals_YYYY-MM-DD.csv` | All signals (executed + filtered) |
| `equity_YYYY-MM-DD.csv` | Equity curve snapshots |
| `trades_YYYY-MM-DD.json` | Full trade metadata (JSON) |

---

## ⚙️ Configuration Reference

```yaml
# config.yaml (override with config.local.yaml or env vars)

strategy:
  timeframe_seconds: 300              # 5-minute candles
  trade_duration_seconds: 300         # 1 candle expiry
  indicators:
    ema_fast: 7
    ema_slow: 26
    rsi_period: 14
    macd_fast: 7
    macd_slow: 26
    macd_signal: 9
    alignment_window: 5               # candles for confirmation

risk:
  account_risk_pct: 0.02              # 2% per trade
  kelly_fraction: 0.25                # Quarter-Kelly
  estimated_win_rate: 0.55
  payout_ratio: 0.95
  max_daily_loss_pct: 0.05            # 5% daily stop
  max_consecutive_losses: 3           # Then halve size
  max_daily_trades: 30
  max_concurrent_trades: 3

sessions:
  enabled: true
  trading_hours_utc:
    - {start: 8, end: 12}   # London
    - {start: 13, end: 17}  # NY Overlap

assets:
  enabled_pairs: [EURUSD, GBPUSD, USDJPY, AUDUSD, USDCAD]
  payout_ratios:
    EURUSD: 0.95
    GBPUSD: 0.95
    USDJPY: 0.92
    AUDUSD: 0.93
    USDCAD: 0.92

execution:
  max_slippage_pct: 0.001
  order_timeout_seconds: 5
  reconnect_attempts: 5
  reconnect_delay_seconds: 5

logging:
  level: INFO
  log_dir: logs
  data_dir: data
```

### Environment Overrides
| Env Var | Config Path | Description |
|---------|-------------|-------------|
| `OLYMPTRADE_TOKEN` | `execution.access_token` | WebSocket auth token |
| `OLYMPTRADE_DEMO` | `execution.demo_mode` | `true` = demo account |
| `LOG_LEVEL` | `logging.level` | DEBUG/INFO/WARNING/ERROR |

---

## 📋 Sample Output

### Trade Log (`data/trades_2026-07-15.csv`)
```csv
timestamp,asset,direction,entry_price,expiry,amount,payout,result,pnl,balance
2026-07-15T08:15:00Z,EURUSD,CALL,1.08452,2026-07-15T08:20:00Z,191.00,181.45,WIN,181.45,10181.45
2026-07-15T08:30:00Z,GBPUSD,CALL,1.29341,2026-07-15T08:35:00Z,195.00,0.00,LOSS,-195.00,9986.45
```

### Signal Log (`data/signals_2026-07-15.csv`)
```csv
timestamp,asset,signal_type,ema_trend,rsi_momentum,macd_confirm,executed,reason
2026-07-15T08:15:00Z,EURUSD,CALL,True,True,True,True,"All confirmed"
2026-07-15T08:20:00Z,EURUSD,CALL,True,False,True,False,"RSI not confirmed"
```

### Equity Curve (`data/equity_2026-07-15.csv`)
```csv
timestamp,balance,equity,drawdown_pct
2026-07-15T08:00:00Z,10000.00,10000.00,0.00
2026-07-15T08:20:00Z,10181.45,10181.45,0.00
2026-07-15T08:35:00Z,9986.45,9986.45,1.92
```

---

## 🛠️ Troubleshooting

| Issue | Solution |
|-------|----------|
| **WebSocket connection fails** | Token expired → re-extract from browser |
| **"Invalid payout" errors** | Pair not available in current session |
| **No trades executed** | Check session hours, asset list, signal alignment |
| **High slippage** | Reduce `max_slippage_pct`, trade major pairs only |
| **Token expires mid-session** | Implement auto-refresh (not yet built) |

---

## ⚠️ Important Disclaimers

> **⚠️ THIS IS EDUCATIONAL SOFTWARE — NOT FINANCIAL ADVICE**

- OlympTrade **does not provide an official API**; this uses a community-reverse-engineered WebSocket protocol
- Access tokens **expire periodically** (typically 24–48 hours) — refresh from browser
- **Fixed Time Trading carries high risk** — you can lose your entire investment
- **Test thoroughly on demo** before any live capital
- **Past performance ≠ future results**
- Use at your own risk — no liability accepted

---

## 🤝 Contributing

```bash
# 1. Fork & clone
git clone https://github.com/YOUR_USERNAME/olymptrade-bot.git

# 2. Create feature branch
git checkout -b feature/amazing-feature

# 3. Commit changes
git commit -m "feat: add amazing feature"

# 4. Push & open PR
git push origin feature/amazing-feature
```

**Ideas for contribution:**
- [ ] Auto token refresh from browser cookies
- [ ] More strategies (mean reversion, breakout)
- [ ] Telegram/Discord notifications
- [ ] Web dashboard for monitoring
- [ ] More asset classes (crypto, stocks)
- [ ] Monte Carlo simulation in backtester

---

## 📄 License

MIT License — see [LICENSE](LICENSE) for details.

---

## 🙏 Acknowledgments

- **OlympTrade community** for WebSocket protocol documentation
- **John Kelly Jr.** — Kelly Criterion (1956)
- **OlympTrade Strategy Guides** — Official educational materials
- **TA-Lib / pandas-ta** — Indicator calculation references

---

<p align="center">
  <b>Built with ❤️ for algorithmic traders</b><br>
  <sub>⭐ Star this repo if you find it useful!</sub>
</p>