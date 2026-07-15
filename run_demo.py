"""
Demo script to run the OlympTrade Bot in paper trading mode.
"""
import asyncio
import sys
import os

# Add project root to path
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from settings import get_config
from strategy.strategy import TripleConfirmStrategy, SignalDirection, Candle
from risk.risk_manager import RiskManager, Position
from trade_logging.trade_logger import TradeLogger
import numpy as np
from datetime import datetime, timezone


async def run_demo():
    """Run a demo with synthetic data."""
    print("=" * 60)
    print("OlympTrade Bot - Demo Mode")
    print("=" * 60)
    
    # Load config
    config = get_config("config/config.yaml")
    print(f"\nConfig loaded:")
    print(f"  Pairs: {config.assets.enabled_pairs}")
    print(f"  Timeframe: {config.strategy.timeframe_seconds}s")
    print(f"  EMA: {config.strategy.ema_fast}/{config.strategy.ema_slow}")
    print(f"  RSI: {config.strategy.rsi_period}")
    print(f"  MACD: {config.strategy.macd_fast}/{config.strategy.macd_slow}/{config.strategy.macd_signal}")
    print(f"  Risk/trade: {config.risk.account_risk_pct:.0%}")
    print(f"  Kelly fraction: {config.risk.kelly_fraction}")
    print(f"  Demo mode: {config.execution.demo_mode}")
    
    # Initialize components
    risk_manager = RiskManager(config.risk)
    strategy = TripleConfirmStrategy(config.strategy)
    trade_logger = TradeLogger(config.execution.data_dir, config.execution.logs_dir)
    
    # Set initial balance
    initial_balance = 10000.0
    risk_manager.update_balance(initial_balance)
    
    print(f"\nStarting balance: ${initial_balance:.2f}")
    
    # Generate synthetic candle data
    print("\nGenerating synthetic market data...")
    candles = generate_synthetic_candles(config.strategy)
    print(f"Generated {len(candles)} candles")
    
    # Run backtest
    print("\nRunning strategy on historical data...")
    signals = strategy.check_signals_batch("EURUSD", candles)
    valid_signals = [s for s in signals if s.is_valid]
    
    print(f"\nTotal signals checked: {len(signals)}")
    print(f"Valid signals: {len(valid_signals)}")
    
    # Simulate trades
    print("\nSimulating trades...")
    trade_count = 0
    wins = 0
    total_pnl = 0.0
    
    for signal in valid_signals:
        trade_count += 1
        
        # Calculate position size
        position_size = risk_manager.calculate_position_size(risk_manager.current_balance)
        
        # Validate
        valid, msg = risk_manager.validate_trade(
            signal.pair, signal.direction.value, position_size,
            account_id=12345, group="demo"
        )
        
        if not valid:
            print(f"  Trade {trade_count} rejected: {msg}")
            continue
        
        # Simulate trade outcome (55% win rate)
        win = np.random.random() < 0.55
        payout = config.risk.payout_rate
        pnl = position_size * payout if win else -position_size
        
        total_pnl += pnl
        if win:
            wins += 1
        
        # Update risk manager - first register position, then close it
        trade_id = f"trade_{trade_count}"
        now = datetime.now(timezone.utc)
        position = Position(
            trade_id=trade_id,
            pair=signal.pair,
            direction=signal.direction.value,
            amount=position_size,
            entry_price=signal.price,
            entry_time=now,
            expiry_time=now,
            account_id=12345,
            group="demo"
        )
        risk_manager.register_position(position)
        
        # Update balance
        risk_manager.update_balance(risk_manager.current_balance + pnl)
        record = risk_manager.close_position(
            trade_id=trade_id,
            exit_price=signal.price * (1 + 0.001 if win else 1 - 0.001),
            pnl=pnl,
            exit_time=now
        )
        
        # Log
        trade_logger.log_signal(signal, executed=True, order_id=f"trade_{trade_count}")
        
        print(f"  Trade {trade_count}: {signal.direction.value} ${position_size:.2f} -> "
              f"{'WIN' if win else 'LOSS'} ${pnl:.2f} | Balance: ${risk_manager.current_balance:.2f}")
    
    # Final stats
    print("\n" + "=" * 60)
    print("DEMO RESULTS")
    print("=" * 60)
    print(f"Total trades: {trade_count}")
    print(f"Wins: {wins} ({wins/trade_count*100:.1f}%)")
    print(f"Losses: {trade_count - wins}")
    print(f"Total PnL: ${total_pnl:.2f}")
    print(f"Final Balance: ${risk_manager.current_balance:.2f}")
    print(f"Return: {(risk_manager.current_balance - initial_balance) / initial_balance * 100:.2f}%")
    
    stats = risk_manager.get_stats()
    print(f"\nRisk Stats:")
    print(f"  Max Drawdown: {stats['max_drawdown']:.2%}")
    print(f"  Consecutive Losses: {stats['consecutive_losses']}")
    print(f"  Daily Trades: {stats['daily_trades']}")
    
    print("\n✅ Demo completed successfully!")


def generate_synthetic_candles(strategy_config, num_candles=500):
    """Generate synthetic candle data with trend changes."""
    candles = []
    base_price = 1.0850
    np.random.seed(42)
    
    # Create distinct market regimes
    regimes = [
        {"start": 0, "end": 100, "trend": -0.00001, "vol": 0.00002},  # slight downtrend
        {"start": 100, "end": 200, "trend": 0, "vol": 0.000015},      # sideways
        {"start": 200, "end": 350, "trend": 0.00003, "vol": 0.00002}, # uptrend
        {"start": 350, "end": 450, "trend": -0.00002, "vol": 0.000025},# downtrend
        {"start": 450, "end": 500, "trend": 0.000025, "vol": 0.00002}, # uptrend
    ]
    
    current_regime = 0
    
    for i in range(num_candles):
        # Find current regime
        while current_regime < len(regimes) - 1 and i >= regimes[current_regime + 1]["start"]:
            current_regime += 1
        
        regime = regimes[current_regime]
        trend = regime["trend"]
        vol = regime["vol"]
        
        # Generate price movement
        change = trend + np.random.normal(0, vol)
        close = base_price + change
        high = close + abs(np.random.normal(0, vol * 0.5))
        low = close - abs(np.random.normal(0, vol * 0.5))
        open_price = base_price + np.random.normal(0, vol * 0.3)
        
        base_price = close
        
        candles.append(Candle(
            timestamp=int(datetime.now(timezone.utc).timestamp()) - (num_candles - i) * 300,
            open=open_price,
            high=high,
            low=low,
            close=close,
            volume=1000
        ))
    
    return candles


if __name__ == "__main__":
    asyncio.run(run_demo())