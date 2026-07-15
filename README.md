# OlympTrade Algorithmic Trading Bot

A professional-grade algorithmic trading bot for OlympTrade's Fixed Time Trading (FTT) platform, featuring a research-backed **Triple-Confirm Trend Following Strategy** with Kelly Criterion position sizing, comprehensive risk management, and production-ready architecture.

## 🎯 Strategy Overview

**Triple-Confirm Trend Following** - All three conditions must align within a 5-candle window:

| Component | Indicator | Condition |
|-----------|-----------|-----------|
| **Trend** | EMA(7) / EMA(26) | EMA7 crosses above EMA26 + Price > EMA7 |
| **Momentum** | RSI(14) | RSI crosses 50 from below, in neutral zone (30-70) |
| **Confirmation** | MACD(7,26,9) | Histogram positive (within last 5 candles) |

**Timeframe**: 5-minute candles | **Trade Duration**: 5 minutes (1 candle)  
**Assets**: Major forex pairs (EURUSD, GBPUSD, USDJPY, AUDUSD, USDCAD)  
**Sessions**: London (08-12 UTC) + NY Overlap (13-17 UTC)

---

## 📊 Risk Management

| Parameter | Value | Rationale |
|-----------|-------|-----------|
| **Max Risk/Trade** | 2% | Conservative, survives drawdowns |
| **Position Sizing** | Quarter-Kelly (25%) | Balances growth vs volatility |
| **Daily Loss Limit** | 5% | Circuit breaker prevents ruin |
| **Max Consecutive Losses** | 3 → 50% size reduction | Adaptive protection |
| **Max Daily Trades** | 30 | Prevents overtrading |
| **Max Concurrent** | 3 | Limits correlation risk |

**Kelly Math** (95% payout):
- Break-even win rate: **51.28%**
- At 55% win rate: Full Kelly = 7.63%, Quarter-Kelly = **1.91%**
- Expected value per trade: **+0.14%** of capital

---

## 🏗️ Architecture

```
olymptrade_bot/
├── config/              # YAML configuration with env overrides
│   ├── config.yaml      # Main config
│   └── __init__.py      # Typed config loader
├── risk/                # Kelly Criterion + Circuit Breakers
│   └── risk_manager.py  # Position sizing, daily limits, drawdown protection
├── strategy/            # Triple-Confirm Strategy
│   └── strategy.py      # EMA + RSI + MACD with 5-candle alignment
├── execution/           # Trade execution & API wrapper
│   └── trade_executor.py # Order lifecycle, OlympTrade API client
├── trade_logging/       # Structured CSV/JSON logging
│   └── trade_logger.py  # Trades, signals, equity curve, system events
├── backtest/            # Historical validation
│   └── backtester.py    # Walk-forward optimization, metrics
├── main.py              # Main orchestrator (WebSocket, loops, shutdown)
├── run_demo.py          # Demo with synthetic data
├── requirements.txt     # Dependencies
└── config.yaml          # Configuration
```

---

## 🚀 Quick Start

### 1. Install Dependencies
```bash
pip install -r requirements.txt
# Core: numpy, pyyaml, websockets, aiohttp
```

### 2. Get Your Access Token
1. Login to OlympTrade in Chrome/Firefox
2. Open DevTools (F12) → Network → WS filter
3. Refresh page, click WebSocket connection to `wss://ws.olymptrade.com`
4. Copy `access_token` from Cookie header

### 3. Configure
```bash
cp config.yaml config.local.yaml
# Edit config.local.yaml with your access_token
# Or set env var: export OLYMPTRADE_TOKEN="your_token_here"
```

### 4. Run Demo (Paper Trading)
```bash
python run_demo.py
```

### 5. Run Live Bot
```bash
python main.py
```

---

## 📈 Backtesting

```python
from backtest.backtester import BacktestEngine
from strategy.strategy import TripleConfirmStrategy, Candle

# Load historical candles (from CSV or API)
candles = load_candles_from_csv("data/EURUSD_5m.csv")

engine = BacktestEngine()
result = engine.run(candles, "EURUSD")

print(f"Win Rate: {result.win_rate:.1%}")
print(f"Expectancy: ${result.expectancy:.2f}/trade")
print(f"Max Drawdown: {result.max_drawdown:.1%}")
print(f"Sharpe: {result.sharpe_ratio:.2f}")

# Walk-forward optimization
from backtest.backtester import WalkForwardOptimizer
optimizer = WalkForwardOptimizer()
best = optimizer.optimize(candles, {
    'ema_fast': [5, 7, 10],
    'ema_slow': [20, 26, 30],
    'rsi_period': [10, 14, 20]
})
```

---

## 📁 Output Files

| File | Description |
|------|-------------|
| `data/trades_YYYY-MM-DD.csv` | All executed trades |
| `data/signals_YYYY-MM-DD.csv` | All signals (executed + filtered) |
| `data/equity_YYYY-MM-DD.csv` | Equity curve snapshots |
| `data/trades_YYYY-MM-DD.json` | Trades with full metadata |
| `logs/bot_YYYY-MM-DD.log` | System events |
| `logs/system_YYYY-MM-DD.log` | Structured JSON events |

---

## ⚙️ Configuration Highlights

```yaml
# config.yaml
strategy:
  timeframe_seconds: 300
  trade_duration_seconds: 300
  indicators:
    ema_fast: 7
    ema_slow: 26
    rsi_period: 14
    macd_fast: 7
    macd_slow: 26
    macd_signal: 9

risk:
  account_risk_pct: 0.02        # 2% per trade
  kelly_fraction: 0.25          # Quarter-Kelly
  estimated_win_rate: 0.55
  max_daily_loss_pct: 0.05
  max_consecutive_losses: 3
  max_daily_trades: 30

sessions:
  enabled: true
  trading_hours_utc:
    - {start: 8, end: 12}      # London
    - {start: 13, end: 17}     # NY Overlap

assets:
  enabled_pairs: [EURUSD, GBPUSD, USDJPY, AUDUSD, USDCAD]
```

---

## ⚠️ Disclaimer

**This is educational software. Not financial advice.**

- OlympTrade does not provide an official API; this uses community-reverse-engineered WebSocket protocol
- Access tokens expire periodically (refresh from browser)
- Fixed Time Trading carries high risk - you can lose your entire investment
- Test thoroughly on demo before live trading
- Past performance ≠ future results

---

## 🤝 Contributing

1. Fork the repository
2. Create feature branch (`git checkout -b feature/amazing-feature`)
3. Commit changes (`git commit -m 'Add amazing feature'`)
4. Push to branch (`git push origin feature/amazing-feature`)
5. Open Pull Request

---

## 📄 License

MIT License - see [LICENSE](LICENSE) for details.

---

## 🙏 Acknowledgments

- OlympTrade community for WebSocket protocol documentation
- Kelly Criterion research by John Kelly Jr. (1956)
- Technical analysis concepts from OlympTrade's official strategy guides