"""
Execution Module: Trade Executor
Handles order placement, position tracking, and WebSocket communication with OlympTrade.
"""
import asyncio
import logging
from dataclasses import dataclass, field
from datetime import datetime
from typing import Optional, Dict, Any, List, Callable, Awaitable
from enum import Enum
import uuid

from settings import get_config
from risk.risk_manager import RiskManager, Position, TradeRecord
from strategy.strategy import Signal, SignalDirection

logger = logging.getLogger(__name__)


class OrderStatus(Enum):
    PENDING = "pending"
    PLACED = "placed"
    FILLED = "filled"
    CANCELLED = "cancelled"
    REJECTED = "rejected"
    EXPIRED = "expired"


class OrderSide(Enum):
    UP = "up"
    DOWN = "down"


@dataclass
class Order:
    order_id: str
    pair: str
    side: OrderSide
    amount: float
    duration_seconds: int
    account_id: int
    group: str
    status: OrderStatus = OrderStatus.PENDING
    created_at: datetime = field(default_factory=datetime.now)
    placed_at: Optional[datetime] = None
    filled_at: Optional[datetime] = None
    entry_price: Optional[float] = None
    exit_price: Optional[float] = None
    pnl: float = 0.0
    OlympTrade_trade_id: Optional[int] = None
    error_message: Optional[str] = None


class TradeExecutor:
    """
    Executes trades via OlympTrade API.
    Manages order lifecycle from signal to completion.
    """
    
    def __init__(self, api_client=None, risk_manager: RiskManager = None):
        self.api_client = api_client
        self.risk_manager = risk_manager or RiskManager()
        self.config = get_config()
        
        # Order tracking
        self.pending_orders: Dict[str, Order] = {}
        self.active_orders: Dict[str, Order] = {}
        self.completed_orders: List[Order] = []
        
        # Callbacks
        self.on_order_filled: Optional[Callable[[Order], Awaitable[None]]] = None
        self.on_order_rejected: Optional[Callable[[Order], Awaitable[None]]] = None
        self.on_position_update: Optional[Callable[[Order], Awaitable[None]]] = None
        
        # State
        self._running = False
        self._order_counter = 0
        
        logger.info("TradeExecutor initialized")
    
    def set_callbacks(self, 
                     on_filled: Callable[[Order], Awaitable[None]] = None,
                     on_rejected: Callable[[Order], Awaitable[None]] = None,
                     on_update: Callable[[Order], Awaitable[None]] = None):
        """Set callback functions for order events."""
        if on_filled:
            self.on_order_filled = on_filled
        if on_rejected:
            self.on_order_rejected = on_rejected
        if on_update:
            self.on_position_update = on_update
    
    async def execute_signal(self, signal: Signal, account_id: int, group: str) -> Optional[Order]:
        """
        Execute a trading signal.
        Returns the created Order or None if rejected.
        """
        # Validate signal
        if not signal.is_valid:
            logger.warning(f"Invalid signal received: {signal}")
            return None
        
        # Get position size from risk manager
        balance = self.risk_manager.current_balance
        if balance <= 0:
            logger.error("Balance not set in risk manager")
            return None
        
        position_size = self.risk_manager.calculate_position_size(balance)
        
        # Validate trade with risk manager
        valid, msg = self.risk_manager.validate_trade(
            pair=signal.pair,
            direction=signal.direction.value,
            amount=position_size,
            account_id=account_id,
            group=group
        )
        
        if not valid:
            logger.warning(f"Trade rejected by risk manager: {msg}")
            return None
        
        # Apply consecutive loss reduction
        reduction = self.risk_manager.get_reduced_size_factor()
        if reduction < 1.0:
            position_size *= reduction
            logger.info(f"Position size reduced by {(1-reduction)*100:.0f}% due to losses: ${position_size:.2f}")
        
        # Create order
        order = Order(
            order_id=str(uuid.uuid4())[:8],
            pair=signal.pair,
            side=OrderSide(signal.direction.value),
            amount=position_size,
            duration_seconds=self.config.strategy.trade_duration_seconds,
            account_id=account_id,
            group=group
        )
        
        # Register with risk manager
        position = Position(
            trade_id=order.order_id,
            pair=signal.pair,
            direction=signal.direction.value,
            amount=position_size,
            entry_price=signal.price,
            entry_time=datetime.now(),
            expiry_time=datetime.now(),
            account_id=account_id,
            group=group
        )
        self.risk_manager.register_position(position)
        
        # Store order
        self.pending_orders[order.order_id] = order
        self._order_counter += 1
        
        logger.info(f"Created order {order.order_id}: {signal.direction.value} {signal.pair} "
                   f"${position_size} for {self.config.strategy.trade_duration_seconds}s")
        
        # Place order via API
        await self._place_order(order, signal.price)
        
        return order
    
    async def _place_order(self, order: Order, entry_price: float):
        """Place order via OlympTrade API."""
        if not self.api_client:
            logger.warning("No API client configured - simulating order placement")
            await self._simulate_fill(order, entry_price)
            return
        
        try:
            order.status = OrderStatus.PLACED
            order.placed_at = datetime.now()
            order.entry_price = entry_price
            
            # Call OlympTrade API
            result = await self.api_client.place_order(
                pair=order.pair,
                amount=order.amount,
                direction=order.side.value,
                duration=order.duration_seconds,
                account_id=order.account_id,
                group=order.group
            )
            
            if result and result.get("id"):
                order.OlympTrade_trade_id = result["id"]
                order.status = OrderStatus.FILLED
                order.filled_at = datetime.now()
                
                # Move to active
                self.active_orders[order.order_id] = order
                del self.pending_orders[order.order_id]
                
                logger.info(f"Order {order.order_id} placed successfully, Trade ID: {order.OlympTrade_trade_id}")
                
                if self.on_order_filled:
                    await self.on_order_filled(order)
            else:
                order.status = OrderStatus.REJECTED
                order.error_message = result.get("d", "Unknown error") if result else "No response"
                logger.error(f"Order {order.order_id} rejected: {order.error_message}")
                
                if self.on_order_rejected:
                    await self.on_order_rejected(order)
                    
        except Exception as e:
            order.status = OrderStatus.REJECTED
            order.error_message = str(e)
            logger.error(f"Error placing order {order.order_id}: {e}")
            
            if self.on_order_rejected:
                await self.on_order_rejected(order)
    
    async def _simulate_fill(self, order: Order, entry_price: float):
        """Simulate order fill for testing without API."""
        await asyncio.sleep(0.1)  # Simulate network latency
        
        order.status = OrderStatus.FILLED
        order.placed_at = datetime.now()
        order.filled_at = datetime.now()
        order.entry_price = entry_price
        order.OlympTrade_trade_id = int(order.order_id, 16) % 1000000
        
        self.active_orders[order.order_id] = order
        if order.order_id in self.pending_orders:
            del self.pending_orders[order.order_id]
        
        logger.info(f"[SIMULATED] Order {order.order_id} filled @ {entry_price:.5f}")
        
        if self.on_order_filled:
            await self.on_order_filled(order)
    
    async def check_positions(self):
        """Check status of active positions (called periodically)."""
        if not self.api_client:
            # For simulation, check expiry
            await self._check_expiry_simulation()
            return
        
        try:
            # Get open trades from API
            open_trades = await self.api_client.get_open_trades(self.config.api)
            
            for order in list(self.active_orders.values()):
                trade_id = order.OlympTrade_trade_id
                if trade_id:
                    # Find matching trade
                    trade = next((t for t in open_trades if t.get("id") == trade_id), None)
                    
                    if not trade:
                        # Trade closed - calculate PnL
                        await self._handle_trade_closed(order)
                        
        except Exception as e:
            logger.error(f"Error checking positions: {e}")
    
    async def _check_expiry_simulation(self):
        """Check simulated position expiry."""
        now = datetime.now()
        for order in list(self.active_orders.values()):
            if order.filled_at:
                elapsed = (now - order.filled_at).total_seconds()
                if elapsed >= order.duration_seconds:
                    # Simulate random outcome for testing
                    import random
                    win = random.random() < 0.55  # 55% win rate
                    payout = self.config.risk.payout_rate
                    pnl = order.amount * payout if win else -order.amount
                    
                    await self._handle_trade_closed(order, pnl=pnl)
    
    async def _handle_trade_closed(self, order: Order, pnl: float = None, exit_price: float = None):
        """Handle trade completion."""
        if pnl is None:
            # Calculate from exit price
            if exit_price and order.entry_price:
                if order.side == OrderSide.UP:
                    pnl = order.amount * self.config.risk.payout_rate if exit_price > order.entry_price else -order.amount
                else:
                    pnl = order.amount * self.config.risk.payout_rate if exit_price < order.entry_price else -order.amount
            else:
                pnl = 0.0
        
        order.exit_price = exit_price
        order.pnl = pnl
        order.status = OrderStatus.FILLED
        
        # Close position in risk manager
        record = self.risk_manager.close_position(
            trade_id=order.order_id,
            exit_price=exit_price or order.entry_price,
            pnl=pnl,
            exit_time=datetime.now()
        )
        
        # Move to completed
        self.completed_orders.append(order)
        if order.order_id in self.active_orders:
            del self.active_orders[order.order_id]
        
        logger.info(f"Trade {order.order_id} closed: PnL=${pnl:.2f} ({'WIN' if pnl > 0 else 'LOSS'})")
        
        if self.on_position_update:
            await self.on_position_update(order)
    
    async def cancel_order(self, order_id: str) -> bool:
        """Cancel a pending order."""
        order = self.pending_orders.get(order_id)
        if not order:
            return False
        
        if self.api_client and order.OlympTrade_trade_id:
            try:
                await self.api_client.cancel_position(order.OlympTrade_trade_id)
            except Exception as e:
                logger.error(f"Error cancelling order: {e}")
        
        order.status = OrderStatus.CANCELLED
        del self.pending_orders[order_id]
        logger.info(f"Order {order_id} cancelled")
        return True
    
    def get_order(self, order_id: str) -> Optional[Order]:
        """Get order by ID."""
        if order_id in self.pending_orders:
            return self.pending_orders[order_id]
        if order_id in self.active_orders:
            return self.active_orders[order_id]
        for o in self.completed_orders:
            if o.order_id == order_id:
                return o
        return None
    
    def get_active_orders(self) -> List[Order]:
        """Get all active orders."""
        return list(self.active_orders.values())
    
    def get_pending_orders(self) -> List[Order]:
        """Get all pending orders."""
        return list(self.pending_orders.values())
    
    def get_stats(self) -> Dict[str, Any]:
        """Get executor statistics."""
        total = len(self.completed_orders)
        wins = sum(1 for o in self.completed_orders if o.pnl > 0)
        total_pnl = sum(o.pnl for o in self.completed_orders)
        
        return {
            'pending_orders': len(self.pending_orders),
            'active_orders': len(self.active_orders),
            'completed_orders': total,
            'wins': wins,
            'losses': total - wins,
            'win_rate': wins / total if total > 0 else 0,
            'total_pnl': total_pnl,
            'order_counter': self._order_counter
        }


class OlympTradeAPIClient:
    """
    Wrapper for OlympTrade websocket client.
    """
    
    def __init__(self, client=None):
        self.client = client
        self.connected = False
    
    async def connect(self, access_token: str):
        """Connect to OlympTrade websocket."""
        if self.client:
            await self.client.start()
            self.connected = self.client.connection.is_connected
        return self.connected
    
    async def disconnect(self):
        """Disconnect from websocket."""
        if self.client:
            await self.client.stop()
            self.connected = False
    
    async def place_order(self, pair: str, amount: float, direction: str, 
                         duration: int, account_id: int, group: str) -> Optional[Dict]:
        """Place a trade order."""
        if not self.client or not self.client.trade:
            return None
        
        return await self.client.trade.place_order(
            pair=pair,
            amount=amount,
            direction=direction,
            duration=duration,
            account_id=account_id,
            group=group
        )
    
    async def get_balance(self) -> Optional[Dict]:
        """Get account balance."""
        if not self.client or not self.client.balance:
            return None
        return await self.client.balance.get_balance()
    
    async def get_open_trades(self, account_id: int) -> List[Dict]:
        """Get open trades."""
        if not self.client or not self.client.trade:
            return []
        return await self.client.trade.get_open_trades(account_id)
    
    async def cancel_position(self, trade_id: int) -> Optional[Dict]:
        """Cancel a position."""
        if not self.client or not self.client.trade:
            return None
        return await self.client.trade.close_position(trade_id)
    
    async def get_candles(self, pair: str, timeframe: int, count: int) -> List[Dict]:
        """Get historical candles."""
        if not self.client or not self.client.market:
            return []
        return await self.client.market.get_candles(pair, timeframe, count)
    
    def register_callback(self, event_code: int, callback: Callable):
        """Register callback for websocket events."""
        if self.client:
            self.client.register_callback(event_code, callback)


def create_executor(access_token: str = None, demo: bool = True) -> TradeExecutor:
    """Factory function to create a fully configured TradeExecutor."""
    from olymptrade_ws import OlympTradeClient
    from settings import get_config
    
    config = get_config()
    
    # Create API client
    api_client = OlympTradeClient(
        access_token=access_token or "",
        log_raw_messages=False,
        uri=config.api.websocket_uri if hasattr(config, 'api') else None
    )
    
    # Create risk manager
    risk_manager = RiskManager(config.risk)
    
    # Create executor
    executor = TradeExecutor(
        api_client=OlympTradeAPIClient(api_client),
        risk_manager=risk_manager
    )
    
    return executor