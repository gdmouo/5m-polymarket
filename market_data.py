import re
import math
import datetime as dt
import requests
import statistics
import json
import threading
import time

from config import (
    SUPPORTED_CRYPTO,
    COINBASE_URL,
    SIDE_UP,
    utc_datetime
)


class _CoinbaseFeed:
    """Share a live ticker and completed candle history across machines."""

    def __init__(self):
        self._lock = threading.Lock()
        self._products = tuple(dict.fromkeys(
            settings['product'] for settings in SUPPORTED_CRYPTO.values()
        ))
        self._started = False
        self._prices = {}
        self._candles = {}
        self._ticker_error = None
        self._candle_errors = {}

    def snapshot(self, product):
        with self._lock:
            if not self._started:
                try:
                    from websocket import create_connection, WebSocketException
                except ImportError as exc:
                    raise RuntimeError('Install websocket-client to use the Coinbase feed.') from exc

                threading.Thread(
                    target=self._run_ticker,
                    args=(create_connection, WebSocketException),
                    daemon=True,
                ).start()
                for product_id in self._products:
                    threading.Thread(
                        target=self._run_candles, args=(product_id,), daemon=True
                    ).start()
                self._started = True

            price = self._prices.get(product)
            candles = self._candles.get(product)
            ticker_error = self._ticker_error
            candle_error = self._candle_errors.get(product)

        now = time.time()
        if price is None or now - price[1] > 30:
            detail = ticker_error or 'waiting for a recent trade'
            raise ValueError(f'Coinbase {product} ticker unavailable: {detail}.')
        if candles is None or now - (candles[0] + 60) > 120:
            detail = candle_error or 'waiting for recent completed candles'
            raise ValueError(f'Coinbase {product} candle history unavailable: {detail}.')
        return price[0], list(candles[1]), candles[2]

    def _run_ticker(self, connect, websocket_error):
        subscription = json.dumps({
            'type': 'subscribe',
            'product_ids': self._products,
            'channels': ['ticker', 'heartbeat'],
        })
        retry_delay = 1
        while True:
            socket = None
            try:
                socket = connect('wss://ws-feed.exchange.coinbase.com', timeout=10)
                socket.send(subscription)
                while True:
                    raw = socket.recv()
                    if not raw:
                        raise OSError('Coinbase closed the WebSocket')
                    message = json.loads(raw)
                    if message.get('type') == 'error':
                        raise OSError(message.get('message') or 'Coinbase subscription error')
                    if message.get('type') == 'heartbeat':
                        retry_delay = 1
                    if message.get('type') == 'ticker':
                        self._store_price(message)
            except (OSError, ValueError, websocket_error) as exc:
                with self._lock:
                    self._prices.clear()
                    self._ticker_error = str(exc)
            finally:
                if socket is not None:
                    socket.shutdown()

            time.sleep(retry_delay)
            retry_delay = min(30, retry_delay * 2)

    def _store_price(self, message):
        product = message.get('product_id')
        if product not in self._products:
            return
        try:
            price = float(message['price'])
            traded_at = utc_datetime(message['time']).timestamp()
        except (AttributeError, KeyError, TypeError, ValueError):
            return
        if not math.isfinite(price) or price <= 0 or traded_at > time.time() + 5:
            return

        with self._lock:
            previous = self._prices.get(product)
            if previous is None or traded_at >= previous[1]:
                self._prices[product] = (price, traded_at)
                self._ticker_error = None

    def _run_candles(self, product):
        with requests.Session() as session:
            while True:
                # Use the minute at request time so an in-progress candle
                # cannot become eligible while the request is in flight.
                cutoff = int(time.time() // 60) * 60
                try:
                    response = session.get(
                        f'{COINBASE_URL}/products/{product}/candles',
                        params={'granularity': 60},
                        timeout=(5, 15),
                    )
                    response.raise_for_status()
                    history = self._candle_statistics(response.json(), cutoff)
                except (requests.RequestException, TypeError, ValueError) as exc:
                    with self._lock:
                        self._candle_errors[product] = str(exc)
                    time.sleep(15)
                    continue

                with self._lock:
                    self._candles[product] = history
                    self._candle_errors.pop(product, None)

                next_refresh = (int(time.time() // 60) + 1) * 60 + 3
                time.sleep(max(0, next_refresh - time.time()))

    @staticmethod
    def _candle_statistics(candles, cutoff):
        if not isinstance(candles, list):
            raise ValueError('Unexpected Coinbase candle response')
        closes = {}
        for candle in candles:
            if not isinstance(candle, (list, tuple)) or len(candle) < 5:
                continue
            timestamp, price = int(candle[0]), float(candle[4])
            if timestamp < cutoff and math.isfinite(price) and price > 0:
                closes[timestamp] = price

        times = sorted(closes)
        returns = tuple(
            math.log(closes[b]) - math.log(closes[a])
            for a, b in zip(times, times[1:]) if b - a == 60
        )
        if len(returns) < 60:
            raise ValueError('Fewer than 60 adjacent one-minute returns')
        sigma = statistics.stdev(returns)
        if not math.isfinite(sigma) or sigma <= 0:
            raise ValueError('Invalid measured volatility')
        return times[-1], returns, sigma


_coinbase = _CoinbaseFeed()


class MarketData:
    def identify_crypto(self, market):
        ticker = str(market.get('ticker') or '').upper()
        series = str(market.get('series_ticker') or '').upper()
        identifiers = (ticker, series)
        from_ids = {symbol for symbol in SUPPORTED_CRYPTO
                    if any(value.startswith('KX' + symbol) for value in identifiers)}
        if len(from_ids) > 1:
            raise ValueError('Conflicting cryptocurrency identifiers; no estimate generated.')
        if len(from_ids) == 1:
            return next(iter(from_ids))

        title = str(market.get('title') or '')
        patterns = {
            'BTC': r'\b(?:BTC|Bitcoin)\b',
            'ETH': r'\b(?:ETH|Ethereum|Ether)\b',
            'SOL': r'\b(?:SOL|Solana)\b',
            'XRP': r'\b(?:XRP|Ripple)\b',
        }
        found = {symbol for symbol, pattern in patterns.items()
                if re.search(pattern, title, re.IGNORECASE)}
        if len(found) != 1:
            raise ValueError('Only unambiguous BTC, ETH and SOL price markets are supported; no estimate generated.')
        return next(iter(found))


    def extract_crypto_threshold(self, market):
        title = ' '.join(str(market.get(k) or '') for k in
                        ('title', 'subtitle', 'yes_sub_title', 'rules_primary')).lower()
        above = bool(re.search(r'\b(?:above|over|greater than|at least|or higher|or more)\b', title))
        below = bool(re.search(r'\b(?:below|under|less than|at most|or lower)\b', title))
        if above == below:
            raise ValueError('Cannot identify an unambiguous ABOVE/BELOW threshold. Dynamic UP/DOWN contracts need the official reference price and settlement feed.')
        direction = 'above' if above else 'below'
        strike = market.get('floor_strike') if above else market.get('cap_strike')
        if strike in (None, ''):
            raise ValueError('No explicit numeric floor_strike/cap_strike; no estimate generated.')
        strike = float(strike)
        if not math.isfinite(strike) or strike <= 0:
            raise ValueError('Invalid cryptocurrency USD threshold; no estimate generated.')
        return direction, strike

    def crypto_statistics(self, market):
        symbol = self.identify_crypto(market)
        product = SUPPORTED_CRYPTO[symbol]['product']
        direction, strike = self.extract_crypto_threshold(market)
        close = utc_datetime(market.get('close_time'))
        now = dt.datetime.now(dt.timezone.utc)
        if close is None or close <= now:
            raise ValueError('Market close time is missing or already passed.')
        minutes_left = (close - now).total_seconds() / 60
        if minutes_left > 24 * 60:
            raise ValueError('This short-horizon crypto model only supports markets closing within 24 hours.')

        spot, returns, sigma_minute = _coinbase.snapshot(product)
        z = math.log(strike / spot) / (sigma_minute * math.sqrt(minutes_left))
        cdf = 0.5 * (1 + math.erf(z / math.sqrt(2)))
        p_yes = 1 - cdf if direction == 'above' else cdf
        return {
            'symbol': symbol,
            'p_yes': min(1, max(0, p_yes)),
            'spot': spot,
            'strike': strike,
            'direction': direction,
            'minutes_left': minutes_left,
            'sigma_minute': sigma_minute,
            'sample_count': len(returns),
            'returns': returns,
            'source': f'Coinbase Exchange {product} WebSocket ticker and cached 1-minute candles',
            'warning': (
                'Exploratory zero-drift lognormal model only. '
                'Coinbase prices may NOT match Kalshi settlement index.'
            )
        }
