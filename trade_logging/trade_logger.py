"""
Logging Module: Structured trade logging to CSV and JSON.
"""
import csv
import json
import logging
from datetime import datetime, date
from pathlib import Path
from typing import Dict, Any, List, Optional
from dataclasses import asdict

from execution.trade_executor import Order, OrderStatus, OrderSide
from risk.risk_manager import TradeRecord, DailyMetrics
from strategy.strategy import Signal, SignalDirection

logger = logging.getLogger(__name__)


class TradeLogger:
    """
    Logs trades, signals, equity, and system events to CSV/JSON files.
    """
    
    def __init__(self, log_dir: str = "logs", data_dir: str = "data"):
        self.log_dir = Path(log_dir)
        self.data_dir = Path(data_dir)
        self.log_dir.mkdir(parents=True, exist_ok=True)
        self.data_dir.mkdir(parents=True, exist_ok=True)
        
        # File paths with date
        today = date.today().isoformat()
        self.trades_csv = self.data_dir / f"trades_{today}.csv"
        self.signals_csv = self.data_dir / f"signals_{today}.csv"
        self.equity_csv = self.data_dir / f"equity_{today}.csv"
        self.system_log = self.log_dir / f"system_{today}.log"
        self.trades_json = self.data_dir / f"trades_{today}.json"
        self.signals_json = self.data_dir / f"signals_{today}.json"
        
        # CSV headers
        self.trade_headers = [
            'timestamp', 'order_id', 'pair', 'direction', 'amount',
            'entry_price', 'exit_price', 'duration_seconds',
            'pnl', 'win', 'trade_id', 'group', 'account_id'
        ]
        
        self.signal_headers = [
            'timestamp', 'pair', 'direction', 'price', 'strength',
            'trend_confirmed', 'momentum_confirmed', 'macd_confirmed',
            'ema_fast', 'ema_slow', 'rsi', 'macd_histogram', 'atr',
            'executed', 'order_id'
        ]
        
        self.equity_headers = [
            'timestamp', 'balance', 'daily_pnl', 'open_positions',
            'daily_trades', 'daily_wins', 'daily_losses',
            'consecutive_losses', 'consecutive_wins', 'max_drawdown'
        ]
        
        # Initialize CSV files with headers
        self._init_csv_files()
        
        # In-memory buffers for JSON
        self._trade_buffer: List[Dict] = []
        self._signal_buffer: List[Dict] = []
        
        logger.info(f"TradeLogger initialized: {self.data_dir}")
    
    def _init_csv_files(self):
        """Initialize CSV files with headers if they don't exist."""
        for filepath, headers in [
            (self.trades_csv, self.trade_headers),
            (self.signals_csv, self.signal_headers),
            (self.equity_csv, self.equity_headers)
        ]:
            if not filepath.exists():
                with open(filepath, 'w', newline='') as f:
                    writer = csv.writer(f)
                    writer.writerow(headers)
    
    def log_trade(self, order: Order):
        """Log a completed trade to CSV and JSON."""
        row = [
            order.filled_at.isoformat() if order.filled_at else '',
            order.order_id,
            order.pair,
            order.side.value,
            order.amount,
            order.entry_price or '',
            order.exit_price or '',
            order.duration_seconds,
            order.pnl,
            '1' if order.pnl > 0 else '0',
            order.OlympTrade_trade_id or '',
            order.group,
            order.account_id
        ]
        
        # Write CSV
        with open(self.trades_csv, 'a', newline='') as f:
            writer = csv.writer(f)
            writer.writerow(row)
        
        # Buffer for JSON
        trade_dict = {
            'order_id': order.order_id,
            'pair': order.pair,
            'direction': order.side.value,
            'amount': order.amount,
            'entry_price': order.entry_price,
            'exit_price': order.exit_price,
            'duration_seconds': order.duration_seconds,
            'pnl': order.pnl,
            'win': order.pnl > 0,
            'trade_id': order.OlympTrade_trade_id,
            'group': order.group,
            'account_id': order.account_id,
            'created_at': order.created_at.isoformat(),
            'placed_at': order.placed_at.isoformat() if order.placed_at else None,
            'filled_at': order.filled_at.isoformat() if order.filled_at else None,
        }
        self._trade_buffer.append(trade_dict)
        self._flush_json_buffer()
    
    def log_signal(self, signal: Signal, executed: bool = False, order_id: str = None):
        """Log a signal (executed or filtered)."""
        row = [
            signal.timestamp.isoformat(),
            signal.pair,
            signal.direction.value,
            signal.price,
            signal.strength,
            '1' if signal.trend_confirmed else '0',
            '1' if signal.momentum_confirmed else '0',
            '1' if signal.macd_confirmed else '0',
            signal.indicators.ema_fast if signal.indicators else '',
            signal.indicators.ema_slow if signal.indicators else '',
            signal.indicators.rsi if signal.indicators else '',
            signal.indicators.macd_histogram if signal.indicators else '',
            signal.indicators.atr if signal.indicators else '',
            '1' if executed else '0',
            order_id or ''
        ]
        
        with open(self.signals_csv, 'a', newline='') as f:
            writer = csv.writer(f)
            writer.writerow(row)
        
        signal_dict = {
            'timestamp': signal.timestamp.isoformat(),
            'pair': signal.pair,
            'direction': signal.direction.value,
            'price': signal.price,
            'strength': signal.strength,
            'confirmations': {
                'trend': signal.trend_confirmed,
                'momentum': signal.momentum_confirmed,
                'macd': signal.macd_confirmed
            },
            'indicators': {
                'ema_fast': signal.indicators.ema_fast if signal.indicators else None,
                'ema_slow': signal.indicators.ema_slow if signal.indicators else None,
                'rsi': signal.indicators.rsi if signal.indicators else None,
                'macd_histogram': signal.indicators.macd_histogram if signal.indicators else None,
                'atr': signal.indicators.atr if signal.indicators else None
            } if signal.indicators else None,
            'executed': executed,
            'order_id': order_id
        }
        self._signal_buffer.append(signal_dict)
        self._flush_json_buffer()
    
    def log_equity(self, metrics: DailyMetrics, balance: float, open_positions: int = 0):
        """Log equity curve point."""
        row = [
            datetime.now().isoformat(),
            balance,
            metrics.daily_pnl,
            open_positions,
            metrics.trades_count,
            metrics.wins,
            metrics.losses,
            metrics.consecutive_losses,
            metrics.consecutive_wins,
            metrics.max_drawdown
        ]
        
        with open(self.equity_csv, 'a', newline='') as f:
            writer = csv.writer(f)
            writer.writerow(row)
    
    def log_system(self, level: str, message: str, **kwargs):
        """Log system event to JSON log."""
        entry = {
            'timestamp': datetime.now().isoformat(),
            'level': level,
            'message': message,
            **kwargs
        }
        
        with open(self.system_log, 'a') as f:
            f.write(json.dumps(entry) + '\n')
    
    def _flush_json_buffer(self):
        """Periodically flush JSON buffers to disk."""
        if len(self._trade_buffer) >= 10:
            self._write_json(self.trades_json, self._trade_buffer)
            self._trade_buffer = []
        if len(self._signal_buffer) >= 50:
            self._write_json(self.signals_json, self._signal_buffer)
            self._signal_buffer = []
    
    def _write_json(self, filepath: Path, data: List[Dict]):
        """Append data to JSON file (creates array)."""
        existing = []
        if filepath.exists():
            try:
                with open(filepath, 'r') as f:
                    existing = json.load(f)
            except (json.JSONDecodeError, OSError):
                existing = []
        
        existing.extend(data)
        with open(filepath, 'w') as f:
            json.dump(existing, f, indent=2)
    
    def flush(self):
        """Flush all buffers."""
        if self._trade_buffer:
            self._write_json(self.trades_json, self._trade_buffer)
            self._trade_buffer = []
        if self._signal_buffer:
            self._write_json(self.signals_json, self._signal_buffer)
            self._signal_buffer = []
    
    def get_today_stats(self) -> Dict[str, Any]:
        """Get today's trading statistics from CSV."""
        stats = {
            'total_trades': 0,
            'wins': 0,
            'losses': 0,
            'total_pnl': 0.0,
            'win_rate': 0.0
        }
        
        if self.trades_csv.exists():
            with open(self.trades_csv, 'r') as f:
                reader = csv.DictReader(f)
                for row in reader:
                    stats['total_trades'] += 1
                    pnl = float(row['pnl'])
                    stats['total_pnl'] += pnl
                    if pnl > 0:
                        stats['wins'] += 1
                    else:
                        stats['losses'] += 1
        
        if stats['total_trades'] > 0:
            stats['win_rate'] = stats['wins'] / stats['total_trades']
        
        return stats


class StructuredLogger:
    """Enhanced logger with structured output for debugging."""
    
    def __init__(self, name: str, log_dir: str = "logs"):
        self.logger = logging.getLogger(name)
        self.log_dir = Path(log_dir)
        self.log_dir.mkdir(parents=True, exist_ok=True)
        
        # File handler with JSON format
        today = date.today().isoformat()
        file_handler = logging.FileHandler(self.log_dir / f"{name}_{today}.log")
        file_handler.setFormatter(logging.Formatter(
            '%(asctime)s | %(levelname)-8s | %(message)s',
            datefmt='%H:%M:%S'
        ))
        self.logger.addHandler(file_handler)
        self.logger.setLevel(logging.DEBUG)
    
    def info(self, msg: str, **kwargs):
        self._log(logging.INFO, msg, **kwargs)
    
    def warning(self, msg: str, **kwargs):
        self._log(logging.WARNING, msg, **kwargs)
    
    def error(self, msg: str, **kwargs):
        self._log(logging.ERROR, msg, **kwargs)
    
    def debug(self, msg: str, **kwargs):
        self._log(logging.DEBUG, msg, **kwargs)
    
    def _log(self, level: int, msg: str, **kwargs):
        extra = ' '.join(f'{k}={v}' for k, v in kwargs.items())
        full_msg = f"{msg} {extra}" if extra else msg
        self.logger.log(level, full_msg)


def setup_logging(log_level: str = "INFO", log_dir: str = "logs"):
    """Setup global logging configuration."""
    log_dir = Path(log_dir)
    log_dir.mkdir(parents=True, exist_ok=True)
    
    today = date.today().isoformat()
    log_file = log_dir / f"bot_{today}.log"
    
    logging.basicConfig(
        level=getattr(logging, log_level.upper()),
        format='%(asctime)s | %(levelname)-8s | %(name)s | %(message)s',
        datefmt='%H:%M:%S',
        handlers=[
            logging.FileHandler(log_file),
            logging.StreamHandler()
        ]
    )
    
    # Reduce noise from libraries
    logging.getLogger('asyncio').setLevel(logging.WARNING)
    logging.getLogger('websockets').setLevel(logging.WARNING)
    logging.getLogger('urllib3').setLevel(logging.WARNING)
    
    return logging.getLogger()