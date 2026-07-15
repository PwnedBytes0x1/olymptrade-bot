"""
Configuration Module: Loads YAML config and provides typed config objects.
"""
import os
from pathlib import Path
from dataclasses import dataclass, field
from typing import List, Optional, Dict, Any
from datetime import datetime, time
import yaml
import logging

logger = logging.getLogger(__name__)


@dataclass
class StrategyConfig:
    timeframe_seconds: int = 300
    trade_duration_seconds: int = 300
    lookback_candles: int = 100
    min_candles_for_signal: int = 30
    
    ema_fast: int = 7
    ema_slow: int = 26
    rsi_period: int = 14
    rsi_threshold: float = 50.0
    macd_fast: int = 12
    macd_slow: int = 26
    macd_signal: int = 9


@dataclass
class RiskConfig:
    account_risk_pct: float = 0.02
    kelly_fraction: float = 0.25
    estimated_win_rate: float = 0.55
    payout_rate: float = 0.95
    max_daily_loss_pct: float = 0.05
    max_consecutive_losses: int = 3
    max_daily_trades: int = 30
    max_concurrent_trades: int = 3
    min_trade_amount: float = 1.0
    max_trade_amount: float = 100.0


@dataclass
class SessionConfig:
    enabled: bool = True
    trading_hours_utc: List[Dict[str, int]] = field(default_factory=lambda: [
        {'start': 8, 'end': 12},
        {'start': 13, 'end': 17}
    ])
    avoid_news_minutes: int = 15
    weekend_trading: bool = False


@dataclass
class AssetsConfig:
    enabled_pairs: List[str] = field(default_factory=lambda: [
        'EURUSD', 'GBPUSD', 'USDJPY', 'AUDUSD', 'USDCAD'
    ])
    min_atr_threshold: float = 0.0005
    max_atr_threshold: float = 0.0020
    min_payout: float = 0.85


@dataclass
class ExecutionConfig:
    demo_mode: bool = True
    log_level: str = "INFO"
    log_trades_csv: bool = True
    log_signals_csv: bool = True
    log_equity_csv: bool = True
    data_dir: str = "data"
    logs_dir: str = "logs"


@dataclass
class APIConfig:
    websocket_uri: str = "wss://ws.olymptrade.com/otp"
    ping_interval: int = 25
    response_timeout: int = 15
    reconnect_attempts: int = 5
    reconnect_delay: int = 5


@dataclass
class BacktestConfig:
    start_date: str = "2024-01-01"
    end_date: str = "2024-12-31"
    initial_balance: float = 10000.0
    commission_per_trade: float = 0.0
    slippage_pct: float = 0.0


@dataclass
class AppConfig:
    strategy: StrategyConfig = field(default_factory=StrategyConfig)
    risk: RiskConfig = field(default_factory=RiskConfig)
    sessions: SessionConfig = field(default_factory=SessionConfig)
    assets: AssetsConfig = field(default_factory=AssetsConfig)
    execution: ExecutionConfig = field(default_factory=ExecutionConfig)
    api: APIConfig = field(default_factory=APIConfig)
    backtest: BacktestConfig = field(default_factory=BacktestConfig)


# Global config instance
_config: Optional[AppConfig] = None


def load_config(config_path: str = None) -> AppConfig:
    """Load configuration from YAML file."""
    global _config
    
    if config_path is None:
        # Try default locations
        for path in [
            Path(__file__).parent.parent / "config.yaml",
            Path(__file__).parent.parent / "config.local.yaml",
            Path("config.yaml"),
            Path("config.local.yaml"),
        ]:
            if path.exists():
                config_path = str(path)
                break
    
    if config_path and Path(config_path).exists():
        logger.info(f"Loading config from: {config_path}")
        with open(config_path, 'r') as f:
            data = yaml.safe_load(f)
    else:
        logger.warning("No config file found, using defaults")
        data = {}
    
    # Build config from loaded data
    strategy_data = data.get('strategy', {}).copy()
    # Flatten indicators if present
    if 'indicators' in strategy_data:
        strategy_data.update(strategy_data.pop('indicators'))
    
    _config = AppConfig(
        strategy=StrategyConfig(**strategy_data),
        risk=RiskConfig(**data.get('risk', {})),
        sessions=SessionConfig(**data.get('sessions', {})),
        assets=AssetsConfig(**data.get('assets', {})),
        execution=ExecutionConfig(**data.get('execution', {})),
        api=APIConfig(**data.get('api', {})),
        backtest=BacktestConfig(**data.get('backtest', {})),
    )
    
    return _config


def get_config(config_path: str = None) -> AppConfig:
    """Get global config instance, loading if necessary."""
    global _config
    if _config is None:
        _config = load_config(config_path)
    return _config


def set_config(config: AppConfig):
    """Set global config instance (for testing)."""
    global _config
    _config = config


def is_trading_session() -> bool:
    """Check if current time is within trading hours."""
    config = get_config()
    if not config.sessions.enabled:
        return True
    
    now_utc = datetime.utcnow()
    current_hour = now_utc.hour + now_utc.minute / 60
    
    for session in config.sessions.trading_hours_utc:
        start = session['start']
        end = session['end']
        if start <= current_hour < end:
            return True
    
    return False


def get_trading_session_info() -> Dict[str, Any]:
    """Get info about current/next trading session."""
    config = get_config()
    now_utc = datetime.utcnow()
    current_hour = now_utc.hour + now_utc.minute / 60
    
    for session in config.sessions.trading_hours_utc:
        start = session['start']
        end = session['end']
        
        if start <= current_hour < end:
            return {
                'in_session': True,
                'session_start': start,
                'session_end': end,
                'hours_remaining': end - current_hour
            }
        
        if current_hour < start:
            return {
                'in_session': False,
                'next_session_start': start,
                'next_session_end': end,
                'hours_until': start - current_hour
            }
    
    # After last session, next is first session tomorrow
    first = config.sessions.trading_hours_utc[0]
    return {
        'in_session': False,
        'next_session_start': first['start'] + 24,
        'next_session_end': first['end'] + 24,
        'hours_until': first['start'] + 24 - current_hour
    }