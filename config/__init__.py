"""
Configuration loader with validation and environment variable support.
"""
import os
import yaml
from pathlib import Path
from typing import Any, Dict, Optional
from dataclasses import dataclass, field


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

    @classmethod
    def from_dict(cls, d: Dict) -> 'StrategyConfig':
        indicators = d.get('indicators', {})
        return cls(
            timeframe_seconds=d.get('timeframe_seconds', 300),
            trade_duration_seconds=d.get('trade_duration_seconds', 300),
            lookback_candles=d.get('lookback_candles', 100),
            min_candles_for_signal=d.get('min_candles_for_signal', 30),
            ema_fast=indicators.get('ema_fast', 7),
            ema_slow=indicators.get('ema_slow', 26),
            rsi_period=indicators.get('rsi_period', 14),
            rsi_threshold=indicators.get('rsi_threshold', 50.0),
            macd_fast=indicators.get('macd_fast', 12),
            macd_slow=indicators.get('macd_slow', 26),
            macd_signal=indicators.get('macd_signal', 9),
        )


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

    @classmethod
    def from_dict(cls, d: Dict) -> 'RiskConfig':
        return cls(
            account_risk_pct=d.get('account_risk_pct', 0.02),
            kelly_fraction=d.get('kelly_fraction', 0.25),
            estimated_win_rate=d.get('estimated_win_rate', 0.55),
            payout_rate=d.get('payout_rate', 0.95),
            max_daily_loss_pct=d.get('max_daily_loss_pct', 0.05),
            max_consecutive_losses=d.get('max_consecutive_losses', 3),
            max_daily_trades=d.get('max_daily_trades', 30),
            max_concurrent_trades=d.get('max_concurrent_trades', 3),
            min_trade_amount=d.get('min_trade_amount', 1.0),
            max_trade_amount=d.get('max_trade_amount', 100.0),
        )

    def validate(self) -> list:
        errors = []
        if not 0 < self.account_risk_pct <= 1:
            errors.append("account_risk_pct must be between 0 and 1")
        if not 0 < self.kelly_fraction <= 1:
            errors.append("kelly_fraction must be between 0 and 1")
        if not 0 < self.estimated_win_rate < 1:
            errors.append("estimated_win_rate must be between 0 and 1")
        if not 0 < self.payout_rate <= 1:
            errors.append("payout_rate must be between 0 and 1")
        if self.min_trade_amount >= self.max_trade_amount:
            errors.append("min_trade_amount must be less than max_trade_amount")
        return errors


@dataclass
class SessionConfig:
    enabled: bool = True
    trading_hours_utc: list = field(default_factory=lambda: [
        {'start': 8, 'end': 12},
        {'start': 13, 'end': 17}
    ])
    avoid_news_minutes: int = 15
    weekend_trading: bool = False

    @classmethod
    def from_dict(cls, d: Dict) -> 'SessionConfig':
        return cls(
            enabled=d.get('enabled', True),
            trading_hours_utc=d.get('trading_hours_utc', [
                {'start': 8, 'end': 12},
                {'start': 13, 'end': 17}
            ]),
            avoid_news_minutes=d.get('avoid_news_minutes', 15),
            weekend_trading=d.get('weekend_trading', False),
        )

    def is_trading_time(self, dt) -> bool:
        """Check if datetime falls within trading hours."""
        if not self.enabled:
            return True
        hour = dt.hour
        for window in self.trading_hours_utc:
            if window['start'] <= hour < window['end']:
                return True
        return False


@dataclass
class AssetsConfig:
    enabled_pairs: list = field(default_factory=lambda: [
        'EURUSD', 'GBPUSD', 'USDJPY', 'AUDUSD', 'USDCAD', 'EURJPY', 'GBPJPY'
    ])
    min_atr_threshold: float = 0.0005
    max_atr_threshold: float = 0.0020
    min_payout: float = 0.85

    @classmethod
    def from_dict(cls, d: Dict) -> 'AssetsConfig':
        return cls(
            enabled_pairs=d.get('enabled_pairs', [
                'EURUSD', 'GBPUSD', 'USDJPY', 'AUDUSD', 'USDCAD', 'EURJPY', 'GBPJPY'
            ]),
            min_atr_threshold=d.get('min_atr_threshold', 0.0005),
            max_atr_threshold=d.get('max_atr_threshold', 0.0020),
            min_payout=d.get('min_payout', 0.85),
        )


@dataclass
class ExecutionConfig:
    demo_mode: bool = True
    log_level: str = "INFO"
    log_trades_csv: bool = True
    log_signals_csv: bool = True
    log_equity_csv: bool = True
    data_dir: str = "data"
    logs_dir: str = "logs"

    @classmethod
    def from_dict(cls, d: Dict) -> 'ExecutionConfig':
        return cls(
            demo_mode=d.get('demo_mode', True),
            log_level=d.get('log_level', "INFO"),
            log_trades_csv=d.get('log_trades_csv', True),
            log_signals_csv=d.get('log_signals_csv', True),
            log_equity_csv=d.get('log_equity_csv', True),
            data_dir=d.get('data_dir', "data"),
            logs_dir=d.get('logs_dir', "logs"),
        )


@dataclass
class APIConfig:
    websocket_uri: str = "wss://ws.olymptrade.com/otp?cid_ver=1&cid_app=web%40OlympTrade%402025.3.26878%4026878&cid_device=%40%40desktop&cid_os=mac_os%4010.15.7"
    ping_interval: int = 25
    response_timeout: int = 15
    reconnect_attempts: int = 5
    reconnect_delay: int = 5

    @classmethod
    def from_dict(cls, d: Dict) -> 'APIConfig':
        return cls(
            websocket_uri=d.get('websocket_uri', cls.websocket_uri),
            ping_interval=d.get('ping_interval', 25),
            response_timeout=d.get('response_timeout', 15),
            reconnect_attempts=d.get('reconnect_attempts', 5),
            reconnect_delay=d.get('reconnect_delay', 5),
        )


@dataclass
class BacktestConfig:
    start_date: str = "2024-01-01"
    end_date: str = "2024-12-31"
    initial_balance: float = 10000.0
    commission_per_trade: float = 0.0
    slippage_pct: float = 0.0

    @classmethod
    def from_dict(cls, d: Dict) -> 'BacktestConfig':
        return cls(
            start_date=d.get('start_date', "2024-01-01"),
            end_date=d.get('end_date', "2024-12-31"),
            initial_balance=d.get('initial_balance', 10000.0),
            commission_per_trade=d.get('commission_per_trade', 0.0),
            slippage_pct=d.get('slippage_pct', 0.0),
        )


@dataclass
class Config:
    strategy: StrategyConfig
    risk: RiskConfig
    sessions: SessionConfig
    assets: AssetsConfig
    execution: ExecutionConfig
    api: APIConfig
    backtest: BacktestConfig

    @classmethod
    def load(cls, config_path: str = "config/config.yaml", local_path: str = "config/config.local.yaml") -> 'Config':
        """Load config from YAML files, with local override."""
        base_config = {}
        
        # Load base config
        if Path(config_path).exists():
            with open(config_path, 'r') as f:
                base_config = yaml.safe_load(f) or {}
        
        # Load local override
        if Path(local_path).exists():
            with open(local_path, 'r') as f:
                local_config = yaml.safe_load(f) or {}
                base_config = cls._deep_merge(base_config, local_config)
        
        # Environment variable overrides
        base_config = cls._apply_env_overrides(base_config)
        
        return cls(
            strategy=StrategyConfig.from_dict(base_config.get('strategy', {})),
            risk=RiskConfig.from_dict(base_config.get('risk', {})),
            sessions=SessionConfig.from_dict(base_config.get('sessions', {})),
            assets=AssetsConfig.from_dict(base_config.get('assets', {})),
            execution=ExecutionConfig.from_dict(base_config.get('execution', {})),
            api=APIConfig.from_dict(base_config.get('api', {})),
            backtest=BacktestConfig.from_dict(base_config.get('backtest', {})),
        )

    @staticmethod
    def _deep_merge(base: Dict, override: Dict) -> Dict:
        """Recursively merge override into base."""
        result = base.copy()
        for key, value in override.items():
            if key in result and isinstance(result[key], dict) and isinstance(value, dict):
                result[key] = Config._deep_merge(result[key], value)
            else:
                result[key] = value
        return result

    @staticmethod
    def _apply_env_overrides(config: Dict) -> Dict:
        """Apply environment variable overrides."""
        env_mappings = {
            'OLYMPTRADE_TOKEN': ('api', 'access_token'),
            'OLYMPTRADE_DEMO': ('execution', 'demo_mode'),
            'OLYMPTRADE_LOG_LEVEL': ('execution', 'log_level'),
        }
        
        for env_var, (section, key) in env_mappings.items():
            value = os.getenv(env_var)
            if value is not None:
                if section not in config:
                    config[section] = {}
                # Type conversion
                if value.lower() in ('true', 'false'):
                    config[section][key] = value.lower() == 'true'
                elif value.isdigit():
                    config[section][key] = int(value)
                else:
                    try:
                        config[section][key] = float(value)
                    except ValueError:
                        config[section][key] = value
        return config

    def validate(self) -> list:
        """Validate all config sections."""
        errors = []
        errors.extend(self.risk.validate())
        return errors


# Global config instance
_config: Optional[Config] = None


def get_config(config_path: str = "config/config.yaml", local_path: str = "config/config.local.yaml") -> Config:
    """Get or create global config instance."""
    global _config
    if _config is None:
        _config = Config.load(config_path, local_path)
        errors = _config.validate()
        if errors:
            raise ValueError(f"Config validation failed: {errors}")
    return _config


def reset_config():
    """Reset global config (for testing)."""
    global _config
    _config = None