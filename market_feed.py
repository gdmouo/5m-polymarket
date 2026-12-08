from contextlib import asynccontextmanager
from collections import deque
import asyncio
from copy import deepcopy
from datetime import datetime, timezone
from threading import Lock
import time

BTC_S_TICKER = "btc"

def current_5m_event_slug(symbol: str) -> str:
    symbol = symbol.strip().lower()
    window_start = int(time.time()) // 300 * 300
    opened = datetime.fromtimestamp(window_start, timezone.utc)
    prefix = "cpc" if symbol == BTC_S_TICKER else f"cpc{symbol}"
    return f"{prefix}-{symbol}-updown-5m-{opened:%Y-%m-%d-%H%M}z"

class MarketFeed:
    def __init__(self):
        self._lock = Lock()
        self._slug = None
        self._book = None
        self._book_received_at = 0
        self._trades = deque(maxlen=20)

    def snapshot(self, slug):
        with self._lock:
            if slug != self._slug:
                return None, []
            book = self._book if time.monotonic() - self._book_received_at <= 10 else None
            return deepcopy(book), deepcopy(list(self._trades))

    @asynccontextmanager
    async def listen(self, ws, slug):
        def on_book(data):
            with self._lock:
                if self._slug == slug and "marketData" in data:
                    self._book = data["marketData"]
                    self._book_received_at = time.monotonic()

        def on_trade(data):
            with self._lock:
                if self._slug == slug:
                    self._trades.append(data)

        ws.on("market_data", on_book)
        ws.on("trade", on_trade)

        with self._lock:
            self._slug = slug
            self._book = None
            self._trades.clear()

        try:
            await asyncio.wait_for(ws.connect(), timeout=10)
            await asyncio.wait_for(
                ws.subscribe("book", "SUBSCRIPTION_TYPE_MARKET_DATA", [slug]), timeout=5
            )
            await asyncio.wait_for(
                ws.subscribe("trades", "SUBSCRIPTION_TYPE_TRADE", [slug]), timeout=5
            )
            yield self
        finally:
            with self._lock:
                self._slug = None
                self._book = None
                self._trades.clear()
            await asyncio.wait_for(ws.close(), timeout=5)

async def follow_market(client, feed, symbol, stop):
    while not stop.is_set():
        slug = current_5m_event_slug(symbol)

        async with feed.listen(client.ws.markets(), slug):
            while not stop.is_set() and current_5m_event_slug(symbol) == slug:
                await asyncio.sleep(0.25)
