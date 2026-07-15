"""
Risk Management Module
Implements Kelly Criterion position sizing, circuit breakers, and drawdown protection.
"""
import math
from dataclasses import dataclass, field
from datetime import datetime, date
from typing import Optional, List, Dict, Any
from enum import Enum
import logging

from settings import RiskConfig, get_config

logger = logging.getLogger(__name__)


class CircuitBreakerReason(Enum):
    DAILY_LOSS_LIMIT = "daily_loss_limit"
    CONSECUTIVE_LOSSES = "consecutive_losses"
    DAILY_TRADE_LIMIT = "daily_trade_limit"
    MAX_CONCURRENT_TRADES = "max_concurrent_trades"
    OUTSIDE_TRADING_HOURS = "outside_trading_hours"
    INSUFFICIENT_BALANCE = "insufficient_balance"
    INVALID_POSITION_SIZE = "invalid_position_size"


class CircuitBreaker(Exception):
    """Raised when a risk limit is hit."""
    def __init__(self, reason: CircuitBreakerReason, message: str, details: Dict = None):
        self.reason = reason
        self.details = details or {}
        super().__init__(message)


@dataclass
class TradeRecord:
    """Record of a completed trade."""
    timestamp: datetime
    pair: str
    direction: str
    amount: float
    entry_price: float
    exit_price: float
    pnl: float
    win: bool
    duration_seconds: int
    trade_id: str


@dataclass
class Position:
    """Active position tracking."""
    trade_id: str
    pair: str
    direction: str
    amount: float
    entry_price: float
    entry_time: datetime
    expiry_time: datetime
    account_id: int
    group: str


@dataclass
class DailyMetrics:
    """Daily trading metrics."""
    date: date
    starting_balance: float
    current_balance: float
    daily_pnl: float = 0.0
    trades_count: int = 0
    wins: int = 0
    losses: int = 0
    consecutive_losses: int = 0
    consecutive_wins: int = 0
    max_drawdown: float = 0.0
    peak_balance: float = 0.0
    
    @property
    def win_rate(self) -> float:
        if self.trades_count == 0:
            return 0.0
        return self.wins / self.trades_count
    
    def is_daily_loss_limit_hit(self, max_loss_pct: float) -> bool:
        if self.starting_balance <= 0:
            return False
        return (self.daily_pnl / self.starting_balance) <= -max_loss_pct


class KellyCalculator:
    """Kelly Criterion calculations for binary options."""
    
    @staticmethod
    def full_kelly(win_rate: float, payout_rate: float) -> float:
        """
        Calculate full Kelly fraction.
        f* = (b * p - q) / b
        where b = payout_rate, p = win_rate, q = 1 - p
        """
        if win_rate <= 0 or win_rate >= 1:
            return 0.0
        if payout_rate <= 0:
            return 0.0
        
        b = payout_rate
        p = win_rate
        q = 1 - p
        
        kelly = (b * p - q) / b
        return max(0.0, kelly)  # Never negative
    
    @staticmethod
    def fractional_kelly(win_rate: float, payout_rate: float, fraction: float = 0.25) -> float:
        """Calculate fractional Kelly (e.g., 0.25 = Quarter-Kelly)."""
        full = KellyCalculator.full_kelly(win_rate, payout_rate)
        return full * fraction
    
    @staticmethod
    def break_even_win_rate(payout_rate: float) -> float:
        """Minimum win rate to break even."""
        return 1 / (1 + payout_rate)
    
    @staticmethod
    def expected_value(win_rate: float, payout_rate: float, bet_fraction: float) -> float:
        """Expected value per unit of capital."""
        win_prob = win_rate
        lose_prob = 1 - win_rate
        win_return = bet_fraction * payout_rate
        lose_return = -bet_fraction
        return win_prob * win_return + lose_prob * lose_return


class RiskManager:
    """
    Comprehensive risk management for OlympTrade bot.
    Handles position sizing, circuit breakers, and trade validation.
    """
    
    def __init__(self, config: RiskConfig = None):
        self.config = config or get_config().risk
        self.daily_metrics: Dict[date, DailyMetrics] = {}
        self.open_positions: Dict[str, Position] = {}
        self.trade_history: List[TradeRecord] = []
        self._current_balance: float = 0.0
        self._starting_daily_balance: float = 0.0
        self._last_balance_update: Optional[datetime] = None
        
        # Pre-calculate Kelly values
        self._full_kelly = KellyCalculator.full_kelly(
            self.config.estimated_win_rate, 
            self.config.payout_rate
        )
        self._fractional_kelly = KellyCalculator.fractional_kelly(
            self.config.estimated_win_rate,
            self.config.payout_rate,
            self.config.kelly_fraction
        )
        self._break_even = KellyCalculator.break_even_win_rate(self.config.payout_rate)
        
        logger.info(f"RiskManager initialized:")
        logger.info(f"  Full Kelly: {self._full_kelly:.4%}")
        logger.info(f"  Fractional Kelly ({self.config.kelly_fraction}): {self._fractional_kelly:.4%}")
        logger.info(f"  Break-even win rate: {self._break_even:.2%}")
        logger.info(f"  Max risk per trade: {self.config.account_risk_pct:.2%}")
        logger.info(f"  Max daily loss: {self.config.max_daily_loss_pct:.2%}")

    def update_balance(self, balance: float, timestamp: datetime = None):
        """Update current account balance and track daily metrics."""
        timestamp = timestamp or datetime.now()
        today = timestamp.date()
        
        if today not in self.daily_metrics:
            self.daily_metrics[today] = DailyMetrics(
                date=today,
                starting_balance=balance,
                current_balance=balance,
                peak_balance=balance
            )
            self._starting_daily_balance = balance
            logger.info(f"New trading day started: {today}, balance: ${balance:.2f}")
        
        metrics = self.daily_metrics[today]
        metrics.current_balance = balance
        
        if balance > metrics.peak_balance:
            metrics.peak_balance = balance
        
        # Calculate drawdown
        if metrics.peak_balance > 0:
            drawdown = (metrics.peak_balance - balance) / metrics.peak_balance
            metrics.max_drawdown = max(metrics.max_drawdown, drawdown)
        
        self._current_balance = balance
        self._last_balance_update = timestamp

    @property
    def current_balance(self) -> float:
        """Get current balance (public accessor)."""
        return self._current_balance

    def get_current_metrics(self) -> DailyMetrics:
        """Get today's metrics."""
        today = datetime.now().date()
        return self.daily_metrics.get(today, DailyMetrics(
            date=today,
            starting_balance=self._current_balance,
            current_balance=self._current_balance
        ))

    def calculate_position_size(self, balance: float = None) -> float:
        """
        Calculate position size using fractional Kelly with hard caps.
        
        Returns position size in account currency (e.g., USD).
        """
        balance = balance or self._current_balance
        if balance <= 0:
            logger.warning("Balance not set, using minimum trade amount")
            return self.config.min_trade_amount
        
        # Kelly-based size
        kelly_size = balance * self._fractional_kelly
        
        # Risk-based size (max % of account)
        risk_size = balance * self.config.account_risk_pct
        
        # Use the SMALLER of the two (more conservative)
        position_size = min(kelly_size, risk_size)
        
        # Apply hard limits
        position_size = max(self.config.min_trade_amount, position_size)
        position_size = min(self.config.max_trade_amount, position_size)
        
        # Round to 2 decimal places (cent precision)
        position_size = round(position_size, 2)
        
        logger.debug(f"Position sizing: balance=${balance:.2f}, "
                     f"kelly=${kelly_size:.2f}, risk=${risk_size:.2f}, "
                     f"final=${position_size:.2f}")
        
        return position_size

    def validate_trade(self, pair: str, direction: str, amount: float, 
                       account_id: int, group: str) -> tuple[bool, str]:
        """
        Validate a trade before placement.
        Returns (is_valid, error_message).
        """
        metrics = self.get_current_metrics()
        
        # Check daily loss limit
        if metrics.is_daily_loss_limit_hit(self.config.max_daily_loss_pct):
            return False, f"Daily loss limit hit: {metrics.daily_pnl:.2f} <= -{self.config.max_daily_loss_pct:.0%}"
        
        # Check daily trade limit
        if metrics.trades_count >= self.config.max_daily_trades:
            return False, f"Daily trade limit reached: {metrics.trades_count}/{self.config.max_daily_trades}"
        
        # Check consecutive losses
        if metrics.consecutive_losses >= self.config.max_consecutive_losses:
            return False, f"Max consecutive losses: {metrics.consecutive_losses}"
        
        # Check concurrent trades
        if len(self.open_positions) >= self.config.max_concurrent_trades:
            return False, f"Max concurrent trades: {len(self.open_positions)}"
        
        # Validate amount
        if amount < self.config.min_trade_amount:
            return False, f"Amount {amount} below minimum {self.config.min_trade_amount}"
        if amount > self.config.max_trade_amount:
            return False, f"Amount {amount} exceeds maximum {self.config.max_trade_amount}"
        if amount > self._current_balance * self.config.account_risk_pct * 2:
            return False, f"Amount {amount} exceeds 2x risk limit"
        
        # Check balance
        if self._current_balance <= 0:
            return False, "Balance not initialized"
        if amount > self._current_balance:
            return False, f"Insufficient balance: {amount} > {self._current_balance}"
        
        return True, ""

    def register_position(self, position: Position):
        """Register a new open position."""
        self.open_positions[position.trade_id] = position
        logger.info(f"Position opened: {position.trade_id} {position.direction} {position.pair} ${position.amount}")

    def close_position(self, trade_id: str, exit_price: float, pnl: float, 
                       exit_time: datetime = None) -> Optional[TradeRecord]:
        """Close a position and record the trade."""
        position = self.open_positions.pop(trade_id, None)
        if not position:
            logger.warning(f"Attempted to close unknown position: {trade_id}")
            return None
        
        exit_time = exit_time or datetime.now()
        win = pnl > 0
        
        record = TradeRecord(
            timestamp=exit_time,
            pair=position.pair,
            direction=position.direction,
            amount=position.amount,
            entry_price=position.entry_price,
            exit_price=exit_price,
            pnl=pnl,
            win=win,
            duration_seconds=int((exit_time - position.entry_time).total_seconds()),
            trade_id=trade_id
        )
        
        self.trade_history.append(record)
        self._update_daily_metrics(record)
        
        logger.info(f"Position closed: {trade_id} PnL=${pnl:.2f} {'WIN' if win else 'LOSS'}")
        return record

    def _update_daily_metrics(self, record: TradeRecord):
        """Update daily metrics with completed trade."""
        today = datetime.now().date()
        metrics = self.daily_metrics.get(today)
        if not metrics:
            return
        
        metrics.trades_count += 1
        metrics.daily_pnl += record.pnl
        
        if record.win:
            metrics.wins += 1
            metrics.consecutive_wins += 1
            metrics.consecutive_losses = 0
        else:
            metrics.losses += 1
            metrics.consecutive_losses += 1
            metrics.consecutive_wins = 0

    def check_circuit_breakers(self) -> List[CircuitBreaker]:
        """Check all circuit breakers, return list of active breakers."""
        breakers = []
        metrics = self.get_current_metrics()
        
        # Daily loss limit
        if metrics.is_daily_loss_limit_hit(self.config.max_daily_loss_pct):
            breakers.append(CircuitBreaker(
                CircuitBreakerReason.DAILY_LOSS_LIMIT,
                f"Daily loss limit hit: {metrics.daily_pnl:.2f}",
                {'daily_pnl': metrics.daily_pnl, 'limit_pct': self.config.max_daily_loss_pct}
            ))
        
        # Consecutive losses
        if metrics.consecutive_losses >= self.config.max_consecutive_losses:
            breakers.append(CircuitBreaker(
                CircuitBreakerReason.CONSECUTIVE_LOSSES,
                f"Consecutive losses: {metrics.consecutive_losses}",
                {'consecutive_losses': metrics.consecutive_losses}
            ))
        
        # Daily trade limit
        if metrics.trades_count >= self.config.max_daily_trades:
            breakers.append(CircuitBreaker(
                CircuitBreakerReason.DAILY_TRADE_LIMIT,
                f"Daily trade limit: {metrics.trades_count}",
                {'trades_count': metrics.trades_count}
            ))
        
        # Concurrent trades
        if len(self.open_positions) >= self.config.max_concurrent_trades:
            breakers.append(CircuitBreaker(
                CircuitBreakerReason.MAX_CONCURRENT_TRADES,
                f"Max concurrent trades: {len(self.open_positions)}",
                {'open_positions': len(self.open_positions)}
            ))
        
        return breakers

    def get_position_size_for_winrate(self, win_rate: float, balance: float = None) -> float:
        """Calculate position size for a specific win rate (for backtesting)."""
        balance = balance or self._current_balance
        kelly = KellyCalculator.fractional_kelly(win_rate, self.config.payout_rate, self.config.kelly_fraction)
        risk_size = self.config.account_risk_pct
        size = balance * min(kelly, risk_size)
        return max(self.config.min_trade_amount, min(self.config.max_trade_amount, round(size, 2)))

    def get_stats(self) -> Dict[str, Any]:
        """Get comprehensive risk statistics."""
        metrics = self.get_current_metrics()
        total_trades = len(self.trade_history)
        wins = sum(1 for t in self.trade_history if t.win)
        
        return {
            'current_balance': self._current_balance,
            'daily_pnl': metrics.daily_pnl,
            'daily_trades': metrics.trades_count,
            'daily_win_rate': metrics.win_rate,
            'consecutive_losses': metrics.consecutive_losses,
            'consecutive_wins': metrics.consecutive_wins,
            'max_drawdown': metrics.max_drawdown,
            'total_trades': total_trades,
            'total_wins': wins,
            'total_losses': total_trades - wins,
            'overall_win_rate': wins / total_trades if total_trades > 0 else 0,
            'open_positions': len(self.open_positions),
            'kelly_full': self._full_kelly,
            'kelly_fractional': self._fractional_kelly,
            'break_even_wr': self._break_even,
        }

    def should_reduce_size(self) -> bool:
        """Check if position size should be reduced due to drawdown."""
        metrics = self.get_current_metrics()
        return metrics.consecutive_losses >= 2

    def get_reduced_size_factor(self) -> float:
        """Get position size reduction factor based on consecutive losses."""
        metrics = self.get_current_metrics()
        if metrics.consecutive_losses >= 5:
            return 0.0  # Stop trading
        elif metrics.consecutive_losses >= 3:
            return 0.5  # Half size
        elif metrics.consecutive_losses >= 2:
            return 0.75  # 75% size
        return 1.0  # Full size


# Singleton instance
_risk_manager: Optional[RiskManager] = None


def get_risk_manager(config: RiskConfig = None) -> RiskManager:
    """Get or create global risk manager instance."""
    global _risk_manager
    if _risk_manager is None:
        _risk_manager = RiskManager(config)
    return _risk_manager


def reset_risk_manager():
    """Reset global risk manager (for testing)."""
    global _risk_manager
    _risk_manager = None