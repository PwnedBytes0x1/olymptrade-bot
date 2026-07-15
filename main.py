"""
Main Orchestrator: OlympTrade Bot
Coordinates all components and runs the trading loop.
"""
import asyncio
import signal
import sys
import logging
from datetime import datetime, timezone
from typing import Dict, List, Optional
from dataclasses import dataclass

from settings import get_config
from settings import AppConfig
from risk.risk_manager import RiskManager, CircuitBreaker, CircuitBreakerReason, Position
from strategy.strategy import TripleConfirmStrategy, Signal, SignalDirection, Candle
from backtest.backtester import BacktestEngine
from trade_logging.trade_logger import TradeLogger, setup_logging, StructuredLogger


@dataclass
class BotState:
    """Current bot state."""
    running: bool = False
    started_at: Optional[datetime] = None
    balance: float = 0.0
    demo_mode: bool = True
    pairs: List[str] = None
    
    def __post_init__(self):
        if self.pairs is None:
            self.pairs = []


class OlympTradeBot:
    """
    Main trading bot orchestrator.
    """
    
    def __init__(self, config_path: str = "config/config.yaml"):
        # Load configuration
        self.config = get_config(config_path)
        
        # Setup logging
        self.logger = setup_logging(
            self.config.execution.log_level,
            self.config.execution.logs_dir
        )
        self.structured_logger = StructuredLogger("bot", self.config.execution.logs_dir)
        
        # Initialize components
        self.risk_manager = RiskManager(self.config.risk)
        self.strategy = TripleConfirmStrategy(self.config.strategy)
        self.strategy_manager = None  # Will be created if multi-pair
        self.trade_logger = TradeLogger(
            self.config.execution.data_dir,
            self.config.execution.logs_dir
        )
        
        # State
        self.state = BotState(
            demo_mode=self.config.execution.demo_mode,
            pairs=self.config.assets.enabled_pairs
        )
        
        # WebSocket client (placeholder - integrate with OlympTrade API)
        self.ws_client = None
        self.candle_buffers: Dict[str, List[Candle]] = {pair: [] for pair in self.state.pairs}
        
        # Control
        self._shutdown = False
        self._tasks: List[asyncio.Task] = []
        
        # Statistics
        self.stats = {
            'signals_generated': 0,
            'signals_executed': 0,
            'signals_filtered': 0,
            'errors': 0
        }
        
        self.logger.info("OlympTradeBot initialized")
        self.logger.info(f"Pairs: {self.state.pairs}")
        self.logger.info(f"Demo mode: {self.state.demo_mode}")
    
    async def start(self):
        """Start the trading bot."""
        self.logger.info("Starting OlympTrade Bot...")
        self.state.running = True
        self.state.started_at = datetime.now(timezone.utc)
        self.state.balance = 10000.0  # Will be updated from API
        
        # Initialize risk manager with starting balance
        self.risk_manager.update_balance(self.state.balance)
        
        # Connect to OlympTrade WebSocket
        await self._connect_websocket()
        
        # Start main tasks
        self._tasks = [
            asyncio.create_task(self._main_loop()),
            asyncio.create_task(self._balance_monitor()),
            asyncio.create_task(self._stats_reporter()),
            asyncio.create_task(self._candle_collector()),
        ]
        
        self.logger.info("Bot started successfully")
        
        # Wait for shutdown
        await asyncio.gather(*self._tasks, return_exceptions=True)
    
    async def stop(self):
        """Stop the trading bot gracefully."""
        self.logger.info("Stopping bot...")
        self._shutdown = True
        self.state.running = False
        
        # Cancel tasks
        for task in self._tasks:
            task.cancel()
        
        # Wait for cancellation
        await asyncio.gather(*self._tasks, return_exceptions=True)
        
        # Disconnect WebSocket
        if self.ws_client:
            await self.ws_client.disconnect()
        
        # Flush logs
        self.trade_logger.flush()
        
        # Final stats
        self._log_final_stats()
        
        self.logger.info("Bot stopped")
    
    async def _connect_websocket(self):
        """Connect to OlympTrade WebSocket API."""
        # TODO: Integrate with actual OlympTrade websocket client
        # from olymptrade_ws import OlympTradeClient
        # self.ws_client = OlympTradeClient(access_token=TOKEN)
        # await self.ws_client.connect()
        # self.ws_client.on_candle = self._on_candle
        # self.ws_client.on_balance = self._on_balance
        # self.ws_client.on_trade_update = self._on_trade_update
        pass
    
    async def _main_loop(self):
        """Main trading loop."""
        self.logger.info("Main trading loop started")
        
        while self.state.running and not self._shutdown:
            try:
                # Check circuit breakers
                breakers = self.risk_manager.check_circuit_breakers()
                if breakers:
                    for breaker in breakers:
                        self.logger.warning(f"Circuit breaker: {breaker.reason.value} - {breaker}")
                    await asyncio.sleep(60)
                    continue
                
                # Check trading session
                if not self._is_trading_session():
                    await asyncio.sleep(30)
                    continue
                
                # Process each pair
                for pair in self.state.pairs:
                    if len(self.candle_buffers[pair]) >= self.config.strategy.min_candles_for_signal:
                        await self._process_pair(pair)
                
                # Sleep until next candle
                await asyncio.sleep(self.config.strategy.timeframe_seconds)
                
            except asyncio.CancelledError:
                break
            except Exception as e:
                self.logger.error(f"Main loop error: {e}")
                self.stats['errors'] += 1
                await asyncio.sleep(5)
    
    async def _process_pair(self, pair: str):
        """Process signals for a single pair."""
        candles = self.candle_buffers[pair]
        
        # Get signal
        signal = self.strategy.check_signal(pair, candles)
        
        if signal.is_valid:
            self.stats['signals_generated'] += 1
            self.logger.info(f"Signal generated: {pair} {signal.direction.value} @ {signal.price:.5f} (strength: {signal.strength:.2f})")
            
            # Log signal
            self.trade_logger.log_signal(signal)
            
            # Validate with risk manager
            position_size = self.risk_manager.calculate_position_size(self.state.balance)
            valid, msg = self.risk_manager.validate_trade(
                pair, signal.direction.value, position_size,
                account_id=12345,  # Will be fetched from API
                group="demo" if self.state.demo_mode else "real"
            )
            
            if valid:
                # Execute trade
                await self._execute_trade(signal, position_size)
            else:
                self.logger.warning(f"Trade rejected by risk manager: {msg}")
                self.stats['signals_filtered'] += 1
        else:
            # Log filtered signal for analysis
            self.trade_logger.log_signal(signal, executed=False)
    
    async def _execute_trade(self, signal: Signal, amount: float):
        """Execute a trade via API."""
        # TODO: Integrate with OlympTrade API
        # trade_id = await self.ws_client.place_order(
        #     pair=signal.pair,
        #     amount=amount,
        #     direction=signal.direction.value,
        #     duration=self.config.strategy.trade_duration_seconds,
        #     account_id=...,
        #     group="demo" if self.state.demo_mode else "real"
        # )
        
        # For now, simulate
        trade_id = f"sim_{datetime.now().timestamp()}"
        self.logger.info(f"Trade executed: {trade_id} {signal.pair} {signal.direction.value} ${amount}")
        
        # Register position with risk manager
        from risk.risk_manager import Position
        position = Position(
            trade_id=trade_id,
            pair=signal.pair,
            direction=signal.direction.value,
            amount=amount,
            entry_price=signal.price,
            entry_time=datetime.now(timezone.utc),
            expiry_time=datetime.now(timezone.utc),  # Will be calculated
            account_id=12345,
            group="demo" if self.state.demo_mode else "real"
        )
        self.risk_manager.register_position(position)
        
        # Log trade
        self.trade_logger.log_signal(signal, executed=True, order_id=trade_id)
        
        self.stats['signals_executed'] += 1
    
    async def _balance_monitor(self):
        """Monitor account balance."""
        while self.state.running and not self._shutdown:
            try:
                # TODO: Fetch balance from API
                # balance = await self.ws_client.get_balance()
                # self.state.balance = balance
                # self.risk_manager.update_balance(balance)
                pass
            except Exception as e:
                self.logger.error(f"Balance monitor error: {e}")
            
            await asyncio.sleep(30)
    
    async def _stats_reporter(self):
        """Report periodic statistics."""
        while self.state.running and not self._shutdown:
            await asyncio.sleep(300)  # Every 5 minutes
            
            stats = self.risk_manager.get_stats()
            self.logger.info(
                f"Stats | Balance: ${stats['current_balance']:.2f} | "
                f"Daily PnL: ${stats['daily_pnl']:.2f} | "
                f"Trades: {stats['daily_trades']} | "
                f"Win Rate: {stats['daily_win_rate']:.1%} | "
                f"Drawdown: {stats['max_drawdown']:.1%}"
            )
    
    async def _candle_collector(self):
        """Collect and buffer candles from WebSocket."""
        # This would be called by WebSocket callbacks
        pass
    
    def _on_candle(self, pair: str, candle_data: dict):
        """Callback for new candle data."""
        candle = Candle.from_api_response(candle_data)
        self.candle_buffers[pair].append(candle)
        
        # Keep buffer size manageable
        max_buffer = self.config.strategy.lookback_candles + 50
        if len(self.candle_buffers[pair]) > max_buffer:
            self.candle_buffers[pair] = self.candle_buffers[pair][-max_buffer:]
    
    def _on_balance(self, balance_data: dict):
        """Callback for balance updates."""
        # Update risk manager
        self.risk_manager.update_balance(self.state.balance)
    
    def _on_trade_update(self, trade_data: dict):
        """Callback for trade updates."""
        trade_id = trade_data.get('id')
        status = trade_data.get('status')
        pnl = trade_data.get('pnl', 0)
        
        if status == 'closed':
            record = self.risk_manager.close_position(trade_id, trade_data.get('exit_price', 0), pnl)
            if record:
                self.logger.info(f"Trade closed: {trade_id} PnL=${pnl:.2f}")
                self.trade_logger.log_trade(record)
    
    def _is_trading_session(self) -> bool:
        """Check if current time is within trading hours."""
        if not self.config.sessions.enabled:
            return True
        
        now = datetime.now(timezone.utc)
        current_hour = now.hour + now.minute / 60
        
        for window in self.config.sessions.trading_hours_utc:
            if window['start'] <= current_hour < window['end']:
                return True
        
        return False
    
    def _log_final_stats(self):
        """Log final statistics on shutdown."""
        runtime = datetime.now(timezone.utc) - self.state.started_at if self.state.started_at else 0
        stats = self.risk_manager.get_stats()
        
        self.logger.info("=" * 50)
        self.logger.info("FINAL STATISTICS")
        self.logger.info("=" * 50)
        self.logger.info(f"Runtime: {runtime}")
        self.logger.info(f"Final Balance: ${stats['current_balance']:.2f}")
        self.logger.info(f"Total PnL: ${stats['daily_pnl']:.2f}")
        self.logger.info(f"Total Trades: {stats['total_trades']}")
        self.logger.info(f"Win Rate: {stats['overall_win_rate']:.1%}")
        self.logger.info(f"Max Drawdown: {stats['max_drawdown']:.1%}")
        self.logger.info(f"Signals Generated: {self.stats['signals_generated']}")
        self.logger.info(f"Signals Executed: {self.stats['signals_executed']}")
        self.logger.info(f"Signals Filtered: {self.stats['signals_filtered']}")
        self.logger.info(f"Errors: {self.stats['errors']}")
        self.logger.info("=" * 50)


async def run_bot(config_path: str = "config/config.yaml"):
    """Entry point for running the bot."""
    bot = OlympTradeBot(config_path)
    
    # Handle shutdown signals
    loop = asyncio.get_running_loop()
    
    def signal_handler():
        asyncio.create_task(bot.stop())
    
    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            loop.add_signal_handler(sig, signal_handler)
        except NotImplementedError:
            pass  # Windows
    
    try:
        await bot.start()
    except KeyboardInterrupt:
        await bot.stop()


if __name__ == "__main__":
    asyncio.run(run_bot())