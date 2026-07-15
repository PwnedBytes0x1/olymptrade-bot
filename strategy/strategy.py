"""
Strategy Module: Triple-Confirm Trend Following
Implements EMA crossover + RSI 50 cross + MACD histogram confirmation.
"""
from dataclasses import dataclass
from datetime import datetime
from typing import Optional, List, Dict, Any
from enum import Enum
import numpy as np
import logging

from settings import StrategyConfig, get_config

logger = logging.getLogger(__name__)


class SignalDirection(Enum):
    UP = "up"
    DOWN = "down"
    NONE = "none"


@dataclass
class Candle:
    timestamp: int
    open: float
    high: float
    low: float
    close: float
    volume: float = 0.0

    @classmethod
    def from_api_response(cls, data: Dict) -> 'Candle':
        return cls(
            timestamp=data.get('t', data.get('time', 0)),
            open=float(data.get('o', data.get('open', 0))),
            high=float(data.get('h', data.get('high', 0))),
            low=float(data.get('l', data.get('low', 0))),
            close=float(data.get('c', data.get('close', 0))),
            volume=float(data.get('v', data.get('volume', 0)))
        )

    def is_bullish(self) -> bool:
        return self.close > self.open

    def is_bearish(self) -> bool:
        return self.close < self.open


@dataclass
class IndicatorValues:
    timestamp: datetime
    ema_fast: float
    ema_slow: float
    rsi: float
    macd: float
    macd_signal: float
    macd_histogram: float
    atr: float


@dataclass
class Signal:
    pair: str
    direction: SignalDirection
    timestamp: datetime
    price: float
    trend_confirmed: bool = False
    momentum_confirmed: bool = False
    macd_confirmed: bool = False
    indicators: Optional[IndicatorValues] = None
    candle_index: int = -1
    strength: float = 0.0

    @property
    def is_valid(self) -> bool:
        return (self.trend_confirmed and 
                self.momentum_confirmed and 
                self.macd_confirmed and
                self.direction != SignalDirection.NONE)


class IndicatorCalculator:
    @staticmethod
    def ema(values: np.ndarray, period: int) -> np.ndarray:
        if len(values) < period:
            return np.full_like(values, np.nan)
        alpha = 2.0 / (period + 1)
        ema_values = np.full_like(values, np.nan)
        ema_values[period - 1] = np.mean(values[:period])
        for i in range(period, len(values)):
            ema_values[i] = alpha * values[i] + (1 - alpha) * ema_values[i - 1]
        first_valid = period - 1
        for i in range(first_valid):
            ema_values[i] = ema_values[first_valid]
        return ema_values

    @staticmethod
    def rsi(values: np.ndarray, period: int = 14) -> np.ndarray:
        if len(values) < period + 1:
            return np.full_like(values, np.nan)
        deltas = np.diff(values)
        gains = np.where(deltas > 0, deltas, 0)
        losses = np.where(deltas < 0, -deltas, 0)
        rsi = np.full_like(values, np.nan)
        avg_gain = np.mean(gains[:period])
        avg_loss = np.mean(losses[:period])
        if avg_loss == 0:
            rsi[period] = 100.0
        else:
            rs = avg_gain / avg_loss
            rsi[period] = 100 - (100 / (1 + rs))
        for i in range(period + 1, len(values)):
            avg_gain = (avg_gain * (period - 1) + gains[i - 1]) / period
            avg_loss = (avg_loss * (period - 1) + losses[i - 1]) / period
            if avg_loss == 0:
                rsi[i] = 100.0
            else:
                rs = avg_gain / avg_loss
                rsi[i] = 100 - (100 / (1 + rs))
        return rsi

    @staticmethod
    def macd(values: np.ndarray, fast: int = 12, slow: int = 26, signal: int = 9) -> tuple:
        ema_fast = IndicatorCalculator.ema(values, fast)
        ema_slow = IndicatorCalculator.ema(values, slow)
        macd_line = ema_fast - ema_slow
        signal_line = IndicatorCalculator.ema(macd_line, signal)
        histogram = macd_line - signal_line
        return macd_line, signal_line, histogram

    @staticmethod
    def atr(high: np.ndarray, low: np.ndarray, close: np.ndarray, period: int = 14) -> np.ndarray:
        if len(high) < period + 1:
            return np.full_like(close, np.nan)
        tr = np.zeros_like(close)
        tr[0] = high[0] - low[0]
        for i in range(1, len(close)):
            tr[i] = max(
                high[i] - low[i],
                abs(high[i] - close[i - 1]),
                abs(low[i] - close[i - 1])
            )
        return IndicatorCalculator.ema(tr, period)


class TripleConfirmStrategy:
    """
    Triple-Confirm Trend Following Strategy:
    1. TREND: EMA(fast) > EMA(slow) AND price > EMA(fast)  [UP]
       EMA(fast) < EMA(slow) AND price < EMA(fast)  [DOWN]
    2. MOMENTUM: RSI crosses 50 from below [UP] / from above [DOWN]
    3. MACD: Histogram positive [UP] / negative [DOWN]
    All 3 must align (within 2-candle window for practical alignment).
    """
    
    def __init__(self, config: StrategyConfig = None):
        self.config = config or get_config().strategy
        self.calculator = IndicatorCalculator()
        
        self._prev_rsi: Dict[str, float] = {}
        self._prev_macd_hist: Dict[str, float] = {}
        self._prev_ema_fast: Dict[str, float] = {}
        self._prev_ema_slow: Dict[str, float] = {}
        
        # History buffers for alignment (last 10 candles)
        self._rsi_history: Dict[str, List[float]] = {}
        self._macd_hist_history: Dict[str, List[float]] = {}
        self._ema_fast_history: Dict[str, List[float]] = {}
        self._ema_slow_history: Dict[str, List[float]] = {}
        self._history_size = 10
        
        # Signal cooldown tracking (prevent repeated signals)
        self._last_signal_time: Dict[str, datetime] = {}
        self._signal_cooldown_seconds = 300  # 5 minutes minimum between signals per pair
        
        logger.info(f"TripleConfirmStrategy initialized:")
        logger.info(f"  Timeframe: {self.config.timeframe_seconds}s")
        logger.info(f"  EMA: {self.config.ema_fast}/{self.config.ema_slow}")
        logger.info(f"  RSI: {self.config.rsi_period} (threshold: {self.config.rsi_threshold})")
        logger.info(f"  MACD: {self.config.macd_fast}/{self.config.macd_slow}/{self.config.macd_signal}")

    def calculate_indicators(self, candles: List[Candle]) -> Optional[IndicatorValues]:
        if len(candles) < max(self.config.ema_slow, self.config.rsi_period, self.config.macd_slow) + 10:
            return None
        
        closes = np.array([c.close for c in candles], dtype=np.float64)
        highs = np.array([c.high for c in candles], dtype=np.float64)
        lows = np.array([c.low for c in candles], dtype=np.float64)
        
        ema_fast = self.calculator.ema(closes, self.config.ema_fast)
        ema_slow = self.calculator.ema(closes, self.config.ema_slow)
        rsi = self.calculator.rsi(closes, self.config.rsi_period)
        macd, macd_signal, macd_hist = self.calculator.macd(
            closes, self.config.macd_fast, self.config.macd_slow, self.config.macd_signal
        )
        atr = self.calculator.atr(highs, lows, closes, 14)
        
        idx = -1
        return IndicatorValues(
            timestamp=datetime.fromtimestamp(candles[-1].timestamp),
            ema_fast=float(ema_fast[idx]),
            ema_slow=float(ema_slow[idx]),
            rsi=float(rsi[idx]),
            macd=float(macd[idx]),
            macd_signal=float(macd_signal[idx]),
            macd_histogram=float(macd_hist[idx]),
            atr=float(atr[idx])
        )

    def check_signal(self, pair: str, candles: List[Candle]) -> Signal:
        """Streaming mode: called once per new candle."""
        if len(candles) < self.config.min_candles_for_signal:
            return Signal(pair=pair, direction=SignalDirection.NONE, 
                         timestamp=datetime.now(), price=0, strength=0)
        
        indicators = self.calculate_indicators(candles)
        if not indicators:
            return Signal(pair=pair, direction=SignalDirection.NONE,
                         timestamp=datetime.now(), price=0, strength=0)
        
        current_price = candles[-1].close
        signal = Signal(
            pair=pair,
            direction=SignalDirection.NONE,
            timestamp=datetime.now(),
            price=current_price,
            indicators=indicators,
            candle_index=len(candles) - 1
        )
        
        # Get previous values
        prev_rsi = self._prev_rsi.get(pair)
        prev_macd_hist = self._prev_macd_hist.get(pair)
        prev_ema_fast = self._prev_ema_fast.get(pair)
        prev_ema_slow = self._prev_ema_slow.get(pair)
        
        # Update previous values
        self._prev_rsi[pair] = indicators.rsi
        self._prev_macd_hist[pair] = indicators.macd_histogram
        self._prev_ema_fast[pair] = indicators.ema_fast
        self._prev_ema_slow[pair] = indicators.ema_slow
        
        # Update history buffers (keep last 10)
        for hist_dict, value in [
            (self._rsi_history, indicators.rsi),
            (self._macd_hist_history, indicators.macd_histogram),
            (self._ema_fast_history, indicators.ema_fast),
            (self._ema_slow_history, indicators.ema_slow)
        ]:
            if pair not in hist_dict:
                hist_dict[pair] = []
            hist_dict[pair].append(value)
            if len(hist_dict[pair]) > self._history_size:
                hist_dict[pair].pop(0)
        
        if prev_rsi is None or prev_macd_hist is None:
            return signal
        
        # Trend
        ema_bullish = indicators.ema_fast > indicators.ema_slow and current_price > indicators.ema_fast
        ema_bearish = indicators.ema_fast < indicators.ema_slow and current_price < indicators.ema_fast
        ema_cross_up = prev_ema_fast <= prev_ema_slow and indicators.ema_fast > indicators.ema_slow
        ema_cross_down = prev_ema_fast >= prev_ema_slow and indicators.ema_fast < indicators.ema_slow
        trend_up = ema_cross_up or (ema_bullish and prev_ema_fast > prev_ema_slow)
        trend_down = ema_cross_down or (ema_bearish and prev_ema_fast < prev_ema_slow)
        
        # Momentum
        rsi_cross_up = prev_rsi <= self.config.rsi_threshold < indicators.rsi
        rsi_cross_down = prev_rsi >= self.config.rsi_threshold > indicators.rsi
        rsi_neutral = 30 < indicators.rsi < 70
        momentum_up = rsi_cross_up and rsi_neutral
        momentum_down = rsi_cross_down and rsi_neutral
        
        # MACD - use history buffer for alignment
        macd_hist_up = indicators.macd_histogram > 0
        macd_hist_down = indicators.macd_histogram < 0
        macd_hist = self._macd_hist_history.get(pair, [])
        recent_macd_up = any(v > 0 for v in macd_hist)
        recent_macd_down = any(v < 0 for v in macd_hist)
        macd_confirm_up = macd_hist_up or recent_macd_up
        macd_confirm_down = macd_hist_down or recent_macd_down
        
        # Trend/Momentum alignment using history buffers
        rsi_hist = self._rsi_history.get(pair, [])
        ema_fast_hist = self._ema_fast_history.get(pair, [])
        ema_slow_hist = self._ema_slow_history.get(pair, [])
        
        recent_trend_up = any(f > s for f, s in zip(ema_fast_hist, ema_slow_hist))
        recent_trend_down = any(f < s for f, s in zip(ema_fast_hist, ema_slow_hist))
        recent_momentum_up = any(
            rsi_hist[k-1] <= self.config.rsi_threshold < rsi_hist[k] and 30 < rsi_hist[k] < 70
            for k in range(1, len(rsi_hist))
        )
        recent_momentum_down = any(
            rsi_hist[k-1] >= self.config.rsi_threshold > rsi_hist[k] and 30 < rsi_hist[k] < 70
            for k in range(1, len(rsi_hist))
        )
        
        trend_up_aligned = trend_up or recent_trend_up
        trend_down_aligned = trend_down or recent_trend_down
        momentum_up_aligned = momentum_up or recent_momentum_up
        momentum_down_aligned = momentum_down or recent_momentum_down
        
        # Check cooldown and set signal
        now = datetime.now()
        
        if trend_up_aligned and momentum_up_aligned and macd_confirm_up:
            last_signal_time = self._last_signal_time.get(pair)
            if last_signal_time is None or (now - last_signal_time).total_seconds() >= 300:
                signal.direction = SignalDirection.UP
                signal.trend_confirmed = True
                signal.momentum_confirmed = True
                signal.macd_confirmed = True
                signal.strength = self._calculate_strength(indicators, SignalDirection.UP)
                self._last_signal_time[pair] = now
        
        elif trend_down_aligned and momentum_down_aligned and macd_confirm_down:
            last_signal_time = self._last_signal_time.get(pair)
            if last_signal_time is None or (now - last_signal_time).total_seconds() >= 300:
                signal.direction = SignalDirection.DOWN
                signal.trend_confirmed = True
                signal.momentum_confirmed = True
                signal.macd_confirmed = True
                signal.strength = self._calculate_strength(indicators, SignalDirection.DOWN)
                self._last_signal_time[pair] = now
        
        if signal.is_valid:
            logger.info(f"SIGNAL [{pair}] {signal.direction.value.upper()} @ {current_price:.5f} "
                       f"| EMA: {indicators.ema_fast:.5f}/{indicators.ema_slow:.5f} "
                       f"| RSI: {indicators.rsi:.1f} "
                       f"| MACD: {indicators.macd_histogram:.5f} "
                       f"| Strength: {signal.strength:.2f}")
        else:
            logger.debug(f"No signal [{pair}] | Trend: {trend_up_aligned}/{trend_down_aligned} "
                        f"| Momentum: {momentum_up_aligned}/{momentum_down_aligned} "
                        f"| MACD: {macd_confirm_up}/{macd_confirm_down}")
        
        return signal

    def check_signals_batch(self, pair: str, candles: List[Candle]) -> List[Signal]:
        """Batch/backtest mode: check signals across entire candle array."""
        if len(candles) < self.config.min_candles_for_signal:
            return []
        
        closes = np.array([c.close for c in candles], dtype=np.float64)
        highs = np.array([c.high for c in candles], dtype=np.float64)
        lows = np.array([c.low for c in candles], dtype=np.float64)
        
        ema_fast = self.calculator.ema(closes, self.config.ema_fast)
        ema_slow = self.calculator.ema(closes, self.config.ema_slow)
        rsi = self.calculator.rsi(closes, self.config.rsi_period)
        macd, macd_signal, macd_hist = self.calculator.macd(
            closes, self.config.macd_fast, self.config.macd_slow, self.config.macd_signal
        )
        atr = self.calculator.atr(highs, lows, closes, 14)
        
        signals = []
        for i in range(self.config.min_candles_for_signal, len(candles)):
            ind = IndicatorValues(
                timestamp=datetime.fromtimestamp(candles[i].timestamp),
                ema_fast=float(ema_fast[i]),
                ema_slow=float(ema_slow[i]),
                rsi=float(rsi[i]),
                macd=float(macd[i]),
                macd_signal=float(macd_signal[i]),
                macd_histogram=float(macd_hist[i]),
                atr=float(atr[i])
            )
            
            if i == 0:
                signals.append(Signal(pair=pair, direction=SignalDirection.NONE, 
                                     timestamp=ind.timestamp, price=candles[i].close,
                                     indicators=ind, candle_index=i))
                continue
            
            current_price = candles[i].close
            prev_ind = IndicatorValues(
                timestamp=datetime.fromtimestamp(candles[i-1].timestamp),
                ema_fast=float(ema_fast[i-1]),
                ema_slow=float(ema_slow[i-1]),
                rsi=float(rsi[i-1]),
                macd=float(macd[i-1]),
                macd_signal=float(macd_signal[i-1]),
                macd_histogram=float(macd_hist[i-1]),
                atr=float(atr[i-1])
            )
            
            signal = Signal(
                pair=pair,
                direction=SignalDirection.NONE,
                timestamp=ind.timestamp,
                price=current_price,
                indicators=ind,
                candle_index=i
            )
            
            # Trend
            ema_bullish = ind.ema_fast > ind.ema_slow and current_price > ind.ema_fast
            ema_bearish = ind.ema_fast < ind.ema_slow and current_price < ind.ema_fast
            ema_cross_up = prev_ind.ema_fast <= prev_ind.ema_slow and ind.ema_fast > ind.ema_slow
            ema_cross_down = prev_ind.ema_fast >= prev_ind.ema_slow and ind.ema_fast < ind.ema_slow
            trend_up = ema_cross_up or (ema_bullish and prev_ind.ema_fast > prev_ind.ema_slow)
            trend_down = ema_cross_down or (ema_bearish and prev_ind.ema_fast < prev_ind.ema_slow)
            
            # Momentum
            rsi_cross_up = prev_ind.rsi <= self.config.rsi_threshold < ind.rsi
            rsi_cross_down = prev_ind.rsi >= self.config.rsi_threshold > ind.rsi
            rsi_neutral = 30 < ind.rsi < 70
            momentum_up = rsi_cross_up and rsi_neutral
            momentum_down = rsi_cross_down and rsi_neutral
            
            # MACD
            macd_hist_up = ind.macd_histogram > 0
            macd_hist_down = ind.macd_histogram < 0
            recent_macd_up = any(v > 0 for v in macd_hist[max(0, i-2):i+1])
            recent_macd_down = any(v < 0 for v in macd_hist[max(0, i-2):i+1])
            macd_confirm_up = macd_hist_up or recent_macd_up
            macd_confirm_down = macd_hist_down or recent_macd_down
            
            # Alignment within 2 candles
            recent_trend_up = any(ema_fast[j] > ema_slow[j] for j in range(max(0, i-2), i+1))
            recent_trend_down = any(ema_fast[j] < ema_slow[j] for j in range(max(0, i-2), i+1))
            recent_momentum_up = any(
                rsi[j-1] <= self.config.rsi_threshold < rsi[j] and 30 < rsi[j] < 70
                for j in range(max(1, i-2), i+1)
            )
            recent_momentum_down = any(
                rsi[j-1] >= self.config.rsi_threshold > rsi[j] and 30 < rsi[j] < 70
                for j in range(max(1, i-2), i+1)
            )
            
            trend_up_aligned = trend_up or recent_trend_up
            trend_down_aligned = trend_down or recent_trend_down
            momentum_up_aligned = momentum_up or recent_momentum_up
            momentum_down_aligned = momentum_down or recent_momentum_down
            
            if trend_up_aligned and momentum_up_aligned and macd_confirm_up:
                signal.direction = SignalDirection.UP
                signal.trend_confirmed = True
                signal.momentum_confirmed = True
                signal.macd_confirmed = True
                signal.strength = self._calculate_strength(ind, SignalDirection.UP)
            
            elif trend_down_aligned and momentum_down_aligned and macd_confirm_down:
                signal.direction = SignalDirection.DOWN
                signal.trend_confirmed = True
                signal.momentum_confirmed = True
                signal.macd_confirmed = True
                signal.strength = self._calculate_strength(ind, SignalDirection.DOWN)
            
            signals.append(signal)
        
        return signals

    def _calculate_strength(self, ind: IndicatorValues, direction: SignalDirection) -> float:
        strength = 0.0
        rsi_dist = abs(ind.rsi - 50) / 50
        strength += 0.3 * rsi_dist
        macd_strength = min(abs(ind.macd_histogram) * 10000, 1.0)
        strength += 0.3 * macd_strength
        ema_sep = abs(ind.ema_fast - ind.ema_slow) / ind.ema_slow if ind.ema_slow > 0 else 0
        strength += 0.2 * min(ema_sep * 100, 1.0)
        atr_pct = ind.atr / ind.ema_slow if ind.ema_slow > 0 else 0
        if 0.0005 <= atr_pct <= 0.002:
            strength += 0.2
        elif atr_pct > 0.002:
            strength += 0.1
        return min(strength, 1.0)

    def get_market_state(self, pair: str, candles: List[Candle]) -> Dict[str, Any]:
        indicators = self.calculate_indicators(candles)
        if not indicators:
            return {'pair': pair, 'state': 'insufficient_data'}
        
        current_price = candles[-1].close
        
        return {
            'pair': pair,
            'price': current_price,
            'trend': 'bullish' if indicators.ema_fast > indicators.ema_slow else 'bearish',
            'ema_fast': indicators.ema_fast,
            'ema_slow': indicators.ema_slow,
            'rsi': indicators.rsi,
            'rsi_zone': 'overbought' if indicators.rsi > 70 else 'oversold' if indicators.rsi < 30 else 'neutral',
            'macd': indicators.macd,
            'macd_signal': indicators.macd_signal,
            'macd_histogram': indicators.macd_histogram,
            'macd_trend': 'bullish' if indicators.macd > indicators.macd_signal else 'bearish',
            'atr': indicators.atr,
            'volatility_pct': indicators.atr / indicators.ema_slow if indicators.ema_slow > 0 else 0,
        }


class StrategyManager:
    def __init__(self, config: StrategyConfig = None):
        self.config = config or get_config().strategy
        self.strategies: Dict[str, TripleConfirmStrategy] = {}
        self.pair_states: Dict[str, Dict] = {}
    
    def get_strategy(self, pair: str) -> TripleConfirmStrategy:
        if pair not in self.strategies:
            self.strategies[pair] = TripleConfirmStrategy(self.config)
        return self.strategies[pair]
    
    def check_all_pairs(self, candles_dict: Dict[str, List[Candle]]) -> List[Signal]:
        signals = []
        for pair, candles in candles_dict.items():
            if len(candles) >= self.config.min_candles_for_signal:
                strategy = self.get_strategy(pair)
                signal = strategy.check_signal(pair, candles)
                if signal.is_valid:
                    signals.append(signal)
                self.pair_states[pair] = strategy.get_market_state(pair, candles)
        return signals
    
    def get_market_states(self) -> Dict[str, Dict]:
        return self.pair_states.copy()