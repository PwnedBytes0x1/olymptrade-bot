"""
Simple OlympTrade Bot - Educational Example
============================================
This demonstrates the core concepts:
1. Connect with access_token
2. Subscribe to real-time price ticks
3. Get historical candles
4. Simple strategy (SMA crossover)
5. Place demo trades

GETTING YOUR ACCESS TOKEN:
1. Login to OlympTrade in browser
2. Open DevTools (F12) → Network → WS filter
3. Find WebSocket connection to wss://ws.olymptrade.com
4. Copy access_token from Cookie header
5. Paste below or use .env file
"""

import asyncio
import os
import logging
from dotenv import load_dotenv

# Load .env if exists
load_dotenv()

# Configure logging
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)-8s | %(message)s",
    datefmt="%H:%M:%S"
)
log = logging.getLogger(__name__)

# Import the API
from olymptrade_ws import OlympTradeClient
from olymptrade_ws.olympconfig import parameters


# ─── CONFIG ──────────────────────────────────────────────────────────────
ACCESS_TOKEN = os.getenv("OLYMPTRADE_TOKEN", "")  # Set in .env or here
PAIR = "EURUSD"              # Asset to trade
TIMEFRAME = 60               # Candle size in seconds (1m)
SMA_FAST = 5                 # Fast SMA period
SMA_SLOW = 20                # Slow SMA period
TRADE_AMOUNT = 1             # $ per trade
TRADE_DURATION = 60          # Trade expiry in seconds
DEMO_MODE = True             # Use demo account
# ─────────────────────────────────────────────────────────────────────────


class SimpleSMABot:
    def __init__(self):
        self.client: OlympTradeClient | None = None
        self.price_history: list[float] = []
        self.demo_account_id: int | None = None
        self.in_trade = False

    async def connect(self):
        """Initialize WebSocket connection."""
        if not ACCESS_TOKEN:
            raise ValueError("ACCESS_TOKEN not set! Check .env or config section.")

        log.info("Connecting to OlympTrade...")
        self.client = OlympTradeClient(
            access_token=ACCESS_TOKEN,
            log_raw_messages=False
        )
        await self.client.start()
        log.info("✅ Connected!")

    async def setup_account(self):
        """Find demo account ID."""
        log.info("Finding demo account...")
        balance_data = await self.client.balance.get_balance()
        
        if balance_data and "d" in balance_data:
            for acc in balance_data["d"]:
                if acc.get("group") == "demo":
                    self.demo_account_id = acc.get("account_id")
                    log.info(f"✅ Demo account: {self.demo_account_id} (balance: {acc.get('amount')})")
                    return

        raise RuntimeError("No demo account found!")

    async def get_historical_candles(self, count: int = 50):
        """Fetch initial candles for SMA calculation."""
        log.info(f"Fetching {count} historical candles...")
        candles = await self.client.market.get_candles(PAIR, TIMEFRAME, count)
        
        if candles:
            # Extract close prices (format: {t, o, h, l, c, v})
            closes = [c.get("close") or c.get("c") for c in candles if c.get("close") or c.get("c")]
            self.price_history = closes
            log.info(f"✅ Loaded {len(closes)} candles | Latest: {closes[-1]:.5f}")

    def calculate_sma(self, period: int) -> float | None:
        """Calculate Simple Moving Average."""
        if len(self.price_history) < period:
            return None
        return sum(self.price_history[-period:]) / period

    def check_signal(self) -> str | None:
        """Check for SMA crossover signal."""
        fast = self.calculate_sma(SMA_FAST)
        slow = self.calculate_sma(SMA_SLOW)
        
        if fast is None or slow is None:
            return None

        # Previous values for crossover detection
        prev_fast = self.calculate_sma(SMA_FAST) if len(self.price_history) > SMA_FAST else None
        prev_slow = self.calculate_sma(SMA_SLOW) if len(self.price_history) > SMA_SLOW else None
        
        if prev_fast is not None and prev_slow is not None:
            # Bullish crossover: fast crosses above slow
            if prev_fast <= prev_slow and fast > slow:
                return "up"
            # Bearish crossover: fast crosses below slow
            if prev_fast >= prev_slow and fast < slow:
                return "down"
        
        return None

    async def on_tick(self, message: dict):
        """Handle real-time price updates."""
        for tick in message.get("d", []):
            if tick.get("p") == PAIR:
                price = tick.get("q")
                if price:
                    self.price_history.append(price)
                    # Keep only needed history
                    if len(self.price_history) > SMA_SLOW + 10:
                        self.price_history = self.price_history[-(SMA_SLOW + 10):]

                    # Check signal if not in trade
                    if not self.in_trade:
                        signal = self.check_signal()
                        if signal:
                            await self.place_trade(signal)

    async def place_trade(self, direction: str):
        """Place a demo trade."""
        if not self.demo_account_id:
            return

        self.in_trade = True
        log.info(f"🎯 SIGNAL: {direction.upper()} | Placing ${TRADE_AMOUNT} trade...")

        result = await self.client.trade.place_order(
            pair=PAIR,
            amount=TRADE_AMOUNT,
            direction=direction,
            duration=TRADE_DURATION,
            account_id=self.demo_account_id,
            group="demo",
            category="digital"
        )

        if result and result.get("id"):
            log.info(f"✅ Trade placed! ID: {result['id']}")
            # Wait for trade to complete, then allow new trades
            asyncio.create_task(self.wait_for_trade_end(result["id"]))
        else:
            log.error(f"❌ Trade failed: {result}")
            self.in_trade = False

    async def wait_for_trade_end(self, trade_id: int):
        """Wait for trade to finish via callback (simplified)."""
        # In production, register callback for E_TRADE_CLOSED (event 26)
        await asyncio.sleep(TRADE_DURATION + 5)
        log.info(f"⏱ Trade {trade_id} expired")
        self.in_trade = False

    async def run(self):
        """Main bot loop."""
        await self.connect()
        await self.setup_account()
        await self.get_historical_candles(100)

        # Subscribe to real-time ticks
        self.client.register_callback(parameters.E_TICK_UPDATE, self.on_tick)
        await self.client.market.subscribe_ticks(PAIR)
        log.info(f"📡 Subscribed to {PAIR} ticks")

        log.info("🤖 Bot running... Press Ctrl+C to stop")
        try:
            while True:
                await asyncio.sleep(1)
        except KeyboardInterrupt:
            log.info("Stopping...")
        finally:
            await self.client.stop()


async def main():
    bot = SimpleSMABot()
    await bot.run()


if __name__ == "__main__":
    asyncio.run(main())