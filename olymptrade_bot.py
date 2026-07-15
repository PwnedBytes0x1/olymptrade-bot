"""
OlympTrade Trading Bot - Complete Example
Based on ChipaDevTeam/OlympTradeAPI

Usage:
1. Get your access_token from browser DevTools (F12) -> Network -> WS -> Cookie header
2. Set ACCESS_TOKEN below or pass as env var
3. Run: python olymptrade_bot.py
"""

import asyncio
import logging
import os
from datetime import datetime
from typing import Optional, List, Dict, Any

from olymptrade_ws import OlympTradeClient
from olymptrade_ws.olympconfig import parameters

# ─── CONFIG ──────────────────────────────────────────────────────────────
ACCESS_TOKEN = os.getenv("OLYMPTRADE_TOKEN", "")  # Set in env or replace ""
PAIR = "EURUSD"                                   # Asset to trade
TIMEFRAME = 60                                    # Candle size in seconds
TRADE_AMOUNT = 1                                  # Trade size ($)
TRADE_DURATION = 60                               # Expiry in seconds
USE_DEMO = True                                   # Use demo account
LOG_LEVEL = "INFO"

# Strategy parameters
SMA_FAST = 5
SMA_SLOW = 20
MIN_CANDLES = 30
# ────────────────────────────────────────────────────────────────────────

logging.basicConfig(
    level=getattr(logging, LOG_LEVEL),
    format="%(asctime)s | %(levelname)-8s | %(message)s",
    datefmt="%H:%M:%S"
)
log = logging.getLogger("olymptrade_bot")


class OlympTradeBot:
    def __init__(self, token: str):
        self.client = OlympTradeClient(
            access_token=token,
            log_raw_messages=False,
            uri=parameters.DEFAULT_WEBSOCKET_URI
        )
        self.account_id: Optional[int] = None
        self.account_group = "demo" if USE_DEMO else "real"
        self.price_history: List[float] = []
        self.running = False
        self.trade_active = False
        self.last_trade_id: Optional[int] = None

    async def start(self):
        log.info("Connecting to OlympTrade WebSocket...")
        await self.client.start()
        await self._initialize_session()
        log.info("✅ Connected and initialized")

    async def _initialize_session(self):
        """Initialize session: subscribe to balance, find account ID."""
        # Wait for balance update to get account info
        balance = await self.client.balance.get_balance(timeout=15)
        if not balance or "d" not in balance:
            raise RuntimeError("Failed to get balance data")

        for acc in balance["d"]:
            if acc.get("group") == self.account_group:
                self.account_id = acc["account_id"]
                log.info(f"Found {self.account_group} account: {self.account_id} (balance: {acc.get('amount')})")
                break

        if not self.account_id:
            raise RuntimeError(f"No {self.account_group} account found")

        # Subscribe to real-time ticks
        await self.client.market.subscribe_ticks(PAIR)
        # Register callbacks for trade events
        self._register_trade_callbacks()

    def _register_trade_callbacks(self):
        """Register callbacks for trade updates (events 21, 22, 26)."""
        self.client.register_callback(parameters.E_TRADE_UPDATE_INTERIM, self._on_trade_update)
        self.client.register_callback(parameters.E_TRADE_ACCEPTED, self._on_trade_update)
        self.client.register_callback(parameters.E_TRADE_CLOSED, self._on_trade_closed)

    async def _on_trade_update(self, msg: Dict[str, Any]):
        """Handle interim trade updates."""
        for trade in msg.get("d", []):
            tid = trade.get("id")
            status = trade.get("status")
            pnl = trade.get("interim_balance_change")
            if tid == self.last_trade_id:
                log.info(f"📊 Trade {tid} | Status: {status} | PnL: {pnl}")

    async def _on_trade_closed(self, msg: Dict[str, Any]):
        """Handle trade close - final result."""
        for trade in msg.get("d", []):
            tid = trade.get("id")
            if tid == self.last_trade_id:
                pnl = trade.get("balance_change", 0)
                status = trade.get("status")
                log.info(f"🏁 Trade {tid} CLOSED | Status: {status} | PnL: ${pnl:.2f}")
                self.trade_active = False
                self.last_trade_id = None

    async def fetch_candles(self, count: int = 50) -> List[Dict[str, Any]]:
        """Fetch historical candles."""
        candles = await self.client.market.get_candles(PAIR, size=TIMEFRAME, count=count)
        if candles:
            log.info(f"📈 Fetched {len(candles)} candles")
        return candles or []

    def calculate_sma(self, prices: List[float], period: int) -> Optional[float]:
        """Simple Moving Average."""
        if len(prices) < period:
            return None
        return sum(prices[-period:]) / period

    def get_signal(self, candles: List[Dict[str, Any]]) -> Optional[str]:
        """SMA Crossover Strategy: Fast SMA crosses Slow SMA."""
        closes = [c.get("close", 0) for c in candles if "close" in c]
        if len(closes) < SMA_SLOW:
            return None

        sma_fast = self.calculate_sma(closes, SMA_FAST)
        sma_slow = self.calculate_sma(closes, SMA_SLOW)
        prev_fast = self.calculate_sma(closes[:-1], SMA_FAST)
        prev_slow = self.calculate_sma(closes[:-1], SMA_SLOW)

        if None in (sma_fast, sma_slow, prev_fast, prev_slow):
            return None

        # Bullish crossover: fast crosses above slow
        if prev_fast <= prev_slow and sma_fast > sma_slow:
            return "up"
        # Bearish crossover: fast crosses below slow
        if prev_fast >= prev_slow and sma_fast < sma_slow:
            return "down"
        return None

    async def place_trade(self, direction: str) -> bool:
        """Place a trade order."""
        if self.trade_active:
            log.warning("Trade already active, skipping")
            return False

        log.info(f"🚀 Placing {direction.upper()} trade: ${TRADE_AMOUNT} for {TRADE_DURATION}s")
        result = await self.client.trade.place_order(
            pair=PAIR,
            amount=TRADE_AMOUNT,
            direction=direction,
            duration=TRADE_DURATION,
            account_id=self.account_id,
            group=self.account_group
        )

        if result and result.get("id"):
            self.last_trade_id = result["id"]
            self.trade_active = True
            log.info(f"✅ Trade placed! ID: {self.last_trade_id}")
            return True
        else:
            log.error(f"❌ Trade failed: {result}")
            return False

    async def run_strategy_loop(self):
        """Main trading loop."""
        self.running = True
        log.info(f"🤖 Starting strategy loop | Pair: {PAIR} | TF: {TIMEFRAME}s")

        while self.running:
            try:
                # 1. Fetch latest candles
                candles = await self.fetch_candles(MIN_CANDLES)
                if not candles:
                    await asyncio.sleep(5)
                    continue

                # 2. Get signal
                signal = self.get_signal(candles)
                if signal:
                    log.info(f"🎯 Signal: {signal.upper()} | Fast SMA: {self.calculate_sma([c['close'] for c in candles], SMA_FAST):.5f} | Slow SMA: {self.calculate_sma([c['close'] for c in candles], SMA_SLOW):.5f}")
                    await self.place_trade(signal)
                else:
                    log.debug("No signal")

                # 3. Wait for next candle
                await asyncio.sleep(TIMEFRAME)

            except asyncio.CancelledError:
                break
            except Exception as e:
                log.error(f"Loop error: {e}")
                await asyncio.sleep(5)

    async def stop(self):
        log.info("Stopping bot...")
        self.running = False
        if self.trade_active and self.last_trade_id:
            log.info("Waiting for active trade to finish...")
            # Could add close_position here if needed
        await self.client.stop()
        log.info("Bot stopped")


async def main():
    if not ACCESS_TOKEN:
        log.error("❌ Set OLYMPTRADE_TOKEN env var or edit ACCESS_TOKEN in script")
        return

    bot = OlympTradeBot(ACCESS_TOKEN)

    try:
        await bot.start()
        await bot.run_strategy_loop()
    except KeyboardInterrupt:
        log.info("Interrupted by user")
    except Exception as e:
        log.error(f"Fatal error: {e}")
    finally:
        await bot.stop()


if __name__ == "__main__":
    asyncio.run(main())