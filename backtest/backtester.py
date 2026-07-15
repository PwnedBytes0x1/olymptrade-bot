"""
Backtest Module: Historical strategy validation.
"""
import asyncio
import json
import logging
from datetime import datetime, date
from pathlib import Path
from typing import Dict, Any, List, Optional, Tuple
from dataclasses import dataclass, asdict
import numpy as np
import pandas as pd

from settings import get_config
from strategy.strategy import TripleConfirmStrategy, Signal, SignalDirection, Candle
from risk.risk_manager import RiskManager, KellyCalculator

logger = logging.getLogger(__name__)


@dataclass
class BacktestResult:
    """Results from a backtest run."""
    total_trades: int = 0
    wins: int = 0
    losses: int = 0
    win_rate: float = 0.0
    total_pnl: float = 0.0
    avg_win: float = 0.0
    avg_loss: float = 0.0
    expectancy: float = 0.0
    profit_factor: float = 0.0
    max_drawdown: float = 0.0
    max_consecutive_losses: int = 0
    max_consecutive_wins: int = 0
    sharpe_ratio: float = 0.0
    sortino_ratio: float = 0.0
    calmar_ratio: float = 0.0
    kelly_optimal: float = 0.0
    trades: List[Dict] = None
    equity_curve: List[float] = None
    
    def __post_init__(self):
        if self.trades is None:
            self.trades = []
        if self.equity_curve is None:
            self.equity_curve = []


class BacktestEngine:
    """
    Backtests the Triple-Confirm strategy on historical data.
    """
    
    def __init__(self, config=None):
        self.config = config or get_config()
        self.strategy = TripleConfirmStrategy(self.config.strategy)
        self.risk_config = self.config.risk
        
        # Backtest state
        self.balance = self.config.backtest.initial_balance
        self.initial_balance = self.config.backtest.initial_balance
        self.equity_curve = [self.balance]
        self.trades = []
        self.current_drawdown = 0.0
        self.peak_balance = self.balance
        
        # Kelly calculator
        self.kelly_calc = KellyCalculator()
    
    def run(self, candles: List[Candle], pair: str = "EURUSD") -> BacktestResult:
        """Run backtest on historical candles."""
        logger.info(f"Starting backtest on {len(candles)} candles for {pair}")
        
        # Reset state
        self.balance = self.initial_balance
        self.equity_curve = [self.balance]
        self.trades = []
        self.peak_balance = self.balance
        self.current_drawdown = 0.0
        max_consecutive_losses = 0
        max_consecutive_wins = 0
        current_streak = 0
        
        # Get signals in batch mode
        signals = self.strategy.check_signals_batch(pair, candles)
        
        # Filter valid signals
        valid_signals = [s for s in signals if s.is_valid]
        logger.info(f"Found {len(valid_signals)} valid signals out of {len(signals)} total")
        
        # Simulate each trade
        for signal in valid_signals:
            trade_result = self._simulate_trade(signal, candles)
            if trade_result:
                self.trades.append(trade_result)
                self.balance += trade_result['pnl']
                self.equity_curve.append(self.balance)
                
                # Update drawdown
                if self.balance > self.peak_balance:
                    self.peak_balance = self.balance
                dd = (self.peak_balance - self.balance) / self.peak_balance if self.peak_balance > 0 else 0
                self.current_drawdown = max(self.current_drawdown, dd)
                
                # Track streaks
                if trade_result['win']:
                    current_streak = max(1, current_streak + 1) if current_streak >= 0 else 1
                    max_consecutive_wins = max(max_consecutive_wins, current_streak)
                else:
                    current_streak = min(-1, current_streak - 1) if current_streak <= 0 else -1
                    max_consecutive_losses = max(max_consecutive_losses, abs(current_streak))
        
        # Calculate metrics
        return self._calculate_metrics(
            max_consecutive_losses=max_consecutive_losses,
            max_consecutive_wins=max_consecutive_wins
        )
    
    def _simulate_trade(self, signal: Signal, candles: List[Candle]) -> Optional[Dict]:
        """Simulate a single trade outcome."""
        # Position sizing using quarter-Kelly
        kelly_frac = self.kelly_calc.fractional_kelly(
            self.risk_config.estimated_win_rate,
            self.risk_config.payout_rate,
            self.risk_config.kelly_fraction
        )
        risk_frac = self.risk_config.account_risk_pct
        position_size = self.balance * min(kelly_frac, risk_frac)
        
        # Apply limits
        position_size = max(self.risk_config.min_trade_amount, position_size)
        position_size = min(self.risk_config.max_trade_amount, position_size)
        position_size = round(position_size, 2)
        
        if position_size > self.balance:
            return None
        
        # Find entry candle
        entry_idx = signal.candle_index
        if entry_idx >= len(candles):
            return None
        
        entry_price = signal.price
        duration = self.config.strategy.trade_duration_seconds
        timeframe = self.config.strategy.timeframe_seconds
        
        # Calculate expiry candle index
        candles_to_expiry = max(1, duration // timeframe)
        expiry_idx = min(entry_idx + candles_to_expiry, len(candles) - 1)
        
        if expiry_idx >= len(candles):
            return None
        
        exit_price = candles[expiry_idx].close
        
        # Determine win/loss
        if signal.direction == SignalDirection.UP:
            win = exit_price > entry_price
        else:
            win = exit_price < entry_price
        
        # Calculate PnL
        payout = self.risk_config.payout_rate
        pnl = position_size * payout if win else -position_size
        
        return {
            'entry_time': candles[entry_idx].timestamp,
            'exit_time': candles[expiry_idx].timestamp,
            'pair': signal.pair,
            'direction': signal.direction.value,
            'entry_price': entry_price,
            'exit_price': exit_price,
            'amount': position_size,
            'duration_candles': candles_to_expiry,
            'pnl': pnl,
            'win': win,
            'signal_strength': signal.strength,
            'signal_indicators': signal.indicators.to_dict() if signal.indicators else None
        }
    
    def _calculate_metrics(self, max_consecutive_losses: int, max_consecutive_wins: int) -> BacktestResult:
        """Calculate comprehensive backtest metrics."""
        if not self.trades:
            return BacktestResult()
        
        wins = [t for t in self.trades if t['win']]
        losses = [t for t in self.trades if not t['win']]
        
        total_trades = len(self.trades)
        win_count = len(wins)
        loss_count = len(losses)
        win_rate = win_count / total_trades if total_trades > 0 else 0
        
        total_pnl = sum(t['pnl'] for t in self.trades)
        avg_win = np.mean([t['pnl'] for t in wins]) if wins else 0
        avg_loss = np.mean([t['pnl'] for t in losses]) if losses else 0
        
        # Expectancy
        expectancy = win_rate * avg_win + (1 - win_rate) * avg_loss
        
        # Profit factor
        gross_profit = sum(t['pnl'] for t in wins)
        gross_loss = abs(sum(t['pnl'] for t in losses))
        profit_factor = gross_profit / gross_loss if gross_loss > 0 else float('inf')
        
        # Max drawdown
        max_drawdown = self.current_drawdown
        
        # Sharpe ratio (daily)
        if len(self.equity_curve) > 1:
            returns = np.diff(self.equity_curve) / self.equity_curve[:-1]
            if np.std(returns) > 0:
                sharpe = np.mean(returns) / np.std(returns) * np.sqrt(252)  # Annualized
            else:
                sharpe = 0
            
            # Sortino (downside deviation)
            downside_returns = returns[returns < 0]
            if len(downside_returns) > 0 and np.std(downside_returns) > 0:
                sortino = np.mean(returns) / np.std(downside_returns) * np.sqrt(252)
            else:
                sortino = 0
        else:
            sharpe = 0
            sortino = 0
        
        # Calmar ratio
        annual_return = (self.balance / self.initial_balance - 1) * (252 / max(1, total_trades))
        calmar = annual_return / max_drawdown if max_drawdown > 0 else 0
        
        # Kelly optimal (from actual win rate)
        kelly_optimal = self.kelly_calc.full_kelly(win_rate, self.risk_config.payout_rate)
        
        return BacktestResult(
            total_trades=total_trades,
            wins=win_count,
            losses=loss_count,
            win_rate=win_rate,
            total_pnl=total_pnl,
            avg_win=avg_win,
            avg_loss=avg_loss,
            expectancy=expectancy,
            profit_factor=profit_factor,
            max_drawdown=max_drawdown,
            max_consecutive_losses=max_consecutive_losses,
            max_consecutive_wins=max_consecutive_wins,
            sharpe_ratio=sharpe,
            sortino_ratio=sortino,
            calmar_ratio=calmar,
            kelly_optimal=kelly_optimal,
            trades=self.trades,
            equity_curve=self.equity_curve
        )
    
    def save_results(self, result: BacktestResult, filepath: str):
        """Save backtest results to JSON."""
        output = {
            'timestamp': datetime.now().isoformat(),
            'config': {
                'initial_balance': self.initial_balance,
                'pair': 'EURUSD',  # Would be parameter
                'timeframe': self.config.strategy.timeframe_seconds,
                'duration': self.config.strategy.trade_duration_seconds
            },
            'metrics': {
                'total_trades': result.total_trades,
                'wins': result.wins,
                'losses': result.losses,
                'win_rate': result.win_rate,
                'total_pnl': result.total_pnl,
                'avg_win': result.avg_win,
                'avg_loss': result.avg_loss,
                'expectancy': result.expectancy,
                'profit_factor': result.profit_factor,
                'max_drawdown': result.max_drawdown,
                'max_consecutive_losses': result.max_consecutive_losses,
                'max_consecutive_wins': result.max_consecutive_wins,
                'sharpe_ratio': result.sharpe_ratio,
                'sortino_ratio': result.sortino_ratio,
                'calmar_ratio': result.calmar_ratio,
                'kelly_optimal': result.kelly_optimal
            },
            'trades': result.trades,
            'equity_curve': result.equity_curve
        }
        
        with open(filepath, 'w') as f:
            json.dump(output, f, indent=2, default=str)
        
        logger.info(f"Backtest results saved to {filepath}")


class WalkForwardOptimizer:
    """
    Walk-forward optimization for parameter tuning.
    """
    
    def __init__(self, config=None):
        self.config = config or get_config()
        self.engine = BacktestEngine(self.config)
    
    def optimize(self, candles: List[Candle], 
                 param_ranges: Dict[str, List],
                 train_window: int = 5000,
                 test_window: int = 1000,
                 step: int = 500) -> Dict[str, Any]:
        """
        Run walk-forward optimization.
        
        Args:
            candles: Historical candle data
            param_ranges: Dictionary of parameter names to list of values
            train_window: Number of candles for training
            test_window: Number of candles for testing
            step: Step size for rolling window
            
        Returns:
            Best parameters and performance summary
        """
        logger.info("Starting walk-forward optimization...")
        
        best_params = None
        best_score = -float('inf')
        results = []
        
        # Generate parameter combinations
        import itertools
        param_names = list(param_ranges.keys())
        param_values = list(param_ranges.values())
        
        for combo in itertools.product(*param_values):
            params = dict(zip(param_names, combo))
            
            # Update strategy config
            original_ema_fast = self.config.strategy.ema_fast
            original_ema_slow = self.config.strategy.ema_slow
            original_rsi_period = self.config.strategy.rsi_period
            original_macd_fast = self.config.strategy.macd_fast
            original_macd_slow = self.config.strategy.macd_slow
            
            try:
                for k, v in params.items():
                    setattr(self.config.strategy, k, v)
                
                # Recreate strategy with new params
                self.engine.strategy = TripleConfirmStrategy(self.config.strategy)
                
                # Walk-forward
                scores = []
                for i in range(train_window, len(candles) - test_window, step):
                    train_data = candles[max(0, i - train_window):i]
                    test_data = candles[i:i + test_window]
                    
                    if len(train_data) < 100 or len(test_data) < 50:
                        continue
                    
                    # Train (currently just uses params, no ML training)
                    # Test
                    result = self.engine.run(test_data)
                    scores.append(result.expectancy)
                
                if scores:
                    avg_score = np.mean(scores)
                    results.append({
                        'params': params.copy(),
                        'avg_expectancy': avg_score,
                        'scores': scores
                    })
                    
                    if avg_score > best_score:
                        best_score = avg_score
                        best_params = params.copy()
                        logger.info(f"New best: {params} -> expectancy={avg_score:.4f}")
            
            finally:
                # Restore original config
                self.config.strategy.ema_fast = original_ema_fast
                self.config.strategy.ema_slow = original_ema_slow
                self.config.strategy.rsi_period = original_rsi_period
                self.config.strategy.macd_fast = original_macd_fast
                self.config.strategy.macd_slow = original_macd_slow
                self.engine.strategy = TripleConfirmStrategy(self.config.strategy)
        
        # Restore best params
        if best_params:
            for k, v in best_params.items():
                setattr(self.config.strategy, k, v)
            self.engine.strategy = TripleConfirmStrategy(self.config.strategy)
        
        return {
            'best_params': best_params,
            'best_expectancy': best_score,
            'all_results': results
        }


def load_candles_from_csv(filepath: str) -> List[Candle]:
    """Load candles from CSV file."""
    df = pd.read_csv(filepath)
    candles = []
    for _, row in df.iterrows():
        candles.append(Candle(
            timestamp=int(row.get('timestamp', row.get('time', 0))),
            open=float(row['open']),
            high=float(row['high']),
            low=float(row['low']),
            close=float(row['close']),
            volume=float(row.get('volume', 0))
        ))
    return candles


def save_candles_to_csv(candles: List[Candle], filepath: str):
    """Save candles to CSV file."""
    data = []
    for c in candles:
        data.append({
            'timestamp': c.timestamp,
            'open': c.open,
            'high': c.high,
            'low': c.low,
            'close': c.close,
            'volume': c.volume
        })
    df = pd.DataFrame(data)
    df.to_csv(filepath, index=False)