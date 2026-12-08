import numpy as np
from datetime import datetime, timezone
import re
from websockets.sync.client import connect
import json
import time
import requests
from scipy import stats

from config import (
    COINBASE_URL,
    BTC_S_TICKER
)

class WinEstimator:
    def __init__(self, poly_market_api, series):
        self.polymarket = poly_market_api
        self.session = requests.Session()
        self.series = series

        self.strike = None
        self.current_price = None
        self.market_id = None
        self.close_time = None
        self.yes_bid = None
        self.yes_ask = None

        self.closes = None
        self.log_returns = None
        self.vol_1m = None

        if self.series == "btc":
            self.tag = "BTC"
        elif self.series == "eth":
            self.tag = "ETH"
        elif self.series == "sol":
            self.tag = "SOL"
        elif self.series == "xrp":
            self.tag = "XRP"

        self.refresh_market()
        self.refresh_spot()
        self.refresh_volatility()

    def current_5m_event_slug(self, symbol: str) -> str:
        window_start = int(time.time()) // 300 * 300
        opened = datetime.fromtimestamp(window_start, timezone.utc)
        if symbol == BTC_S_TICKER:
            return f"cpc-{symbol.strip().lower()}-updown-5m-{opened:%Y-%m-%d-%H%M}z"
        else:
            return f"cpc{symbol.strip().lower()}-{symbol.strip().lower()}-updown-5m-{opened:%Y-%m-%d-%H%M}z"

    def refresh_market(self):
        self.market_id = self.current_5m_event_slug(self.series)
        market = self.polymarket.markets.retrieve_by_slug(self.market_id)['market']
        strike = market['assetPriceTerms']['priceToBeat']['value']

        if strike is None:
            strike = market['assetPriceTerms']['pendingPriceToBeat']['value']

        if strike is None:
            raise RuntimeError("Strike not published yet")

        self.strike = float(strike)

        self.close_time = datetime.fromisoformat(
            str(market['assetPriceTerms']['windowEnd']).replace("Z", "+00:00")
        )

        #bid = market['bestBidQuote']['value']
        #ask = market['bestAskQuote']['value']

        #self.yes_bid = float(bid) if bid is not None else None
        #self.yes_ask = float(ask) if ask is not None else None

    def get_current_price(self):
        url = "wss://ws-feed.exchange.coinbase.com"

        with connect(url, open_timeout=5) as ws:

            ws.send(json.dumps({
                "type": "subscribe",
                "product_ids": [f"{self.tag}-USD"],
                "channels": ["ticker"]
            }))

            deadline = time.monotonic() + 10

            while time.monotonic() < deadline:
                data = json.loads(ws.recv(timeout=5))

                if data.get("type") == "ticker":
                    return float(data["price"])

            raise TimeoutError("No ticker received")

    def refresh_spot(self):
        self.current_price = self.get_current_price()

    def get_candles(self, lookback_hours=24):

        end = int(time.time()) // 60 * 60
        start = end - lookback_hours * 3600

        candles = {}

        while start < end:

            # Coinbase allows up to 300 candles per request
            batch_end = min(start + 299 * 60, end)

            start_iso = datetime.fromtimestamp(
                start, timezone.utc
            ).isoformat()

            end_iso = datetime.fromtimestamp(
                batch_end, timezone.utc
            ).isoformat()

            response = self.session.get(
                COINBASE_URL + f"/products/{self.tag}-USD/candles",
                params={
                    "granularity": 60,
                    "start": start_iso,
                    "end": end_iso
                },
                timeout=15
            )

            response.raise_for_status()

            for candle in response.json():
                timestamp = candle[0]

                # Exclude unfinished candles
                if start <= timestamp < batch_end:
                    candles[timestamp] = candle

            start = batch_end
            time.sleep(0.15)

        ordered = sorted(candles.values(), key=lambda c: c[0])

        if len(ordered) < 30:
            raise RuntimeError("Not enough historical candles")

        timestamps = np.array([c[0] for c in ordered])

        if np.any(np.diff(timestamps) != 60):
            raise RuntimeError("Missing historical candles")

        return np.array(
            [c[4] for c in ordered],
            dtype=float
        )

    def refresh_volatility(self):

        self.closes = self.get_candles(lookback_hours=24)

        self.log_returns = np.diff(
            np.log(self.closes)
        )

        recent_returns = self.log_returns[-60:]

        self.vol_1m = np.std(
            recent_returns,
            ddof=1
        )

        if not np.isfinite(self.vol_1m) or self.vol_1m <= 0:
            raise RuntimeError("Invalid volatility")

    def realized_vol_15m(self):
        return self.vol_1m * np.sqrt(15)

    def seconds_to_close(self):

        now = datetime.now(timezone.utc)

        return max(
            (self.close_time - now).total_seconds(),
            0
        )

    def minutes_to_close(self):
        return self.seconds_to_close() / 60

    # --------------------------------------------------------
    # Normal distribution of log returns
    # Terminal spot approximation
    # --------------------------------------------------------

    def prob_above_lognormal(self):

        minutes = self.minutes_to_close()

        if minutes <= 0:
            raise RuntimeError("Market has closed")

        threshold = np.log(
            self.strike / self.current_price
        )

        sigma = self.vol_1m * np.sqrt(minutes)

        return float(
            stats.norm.sf(
                threshold,
                loc=0,
                scale=sigma
            )
        )

    # --------------------------------------------------------
    # Empirical probability using historical returns
    # --------------------------------------------------------

    def prob_above_empirical(self):

        minutes = self.minutes_to_close()

        if minutes < 1:
            return None

        horizon = max(1, round(minutes))

        move_needed = np.log(
            self.strike / self.current_price
        )

        rolling_returns = np.convolve(
            self.log_returns,
            np.ones(horizon),
            mode="valid"
        )

        return float(
            np.mean(rolling_returns >= move_needed)
        )

    def report(self):

        p_yes = self.prob_above_lognormal()
        p_no = 1 - p_yes

        empirical = self.prob_above_empirical()

        print("=" * 50)
        print(f"Market:        {self.market_id}")
        print(f"Spot:          ${self.current_price:,.2f}")
        print(f"Strike:        ${self.strike:,.2f}")
        print(f"Seconds left:  {self.seconds_to_close():.1f}")

        print(
            f"Distance:      "
            f"${self.current_price - self.strike:+,.2f}"
        )

        print(f"1m volatility: {self.vol_1m:.4%}")
        print(f"15m volatility:{self.realized_vol_15m():.4%}")

        print("-" * 50)

        print(f"Model P(YES):  {(p_yes*100):.2f}")
        print(f"Model P(NO):   {(p_no*100):.2f}")

        if empirical is not None:
            print(f"Empirical YES: {(empirical*100):.2f}")
            print(f"Empirical NO: {((1 - empirical)*100):.2f}")

        print(f"YES fair value: {p_yes * 100:.2f} cents")
        print(f"NO fair value:  {p_no * 100:.2f} cents")

        if (
            self.yes_bid is not None
            and self.yes_ask is not None
            and 0 < self.yes_bid <= self.yes_ask < 1
        ):

            mid = (self.yes_bid + self.yes_ask) / 2

            print(f"Kalshi midpoint: {mid:.2%}")
            print(f"Kalshi YES ask:  {self.yes_ask:.2%}")

            edge = p_yes - self.yes_ask

            print(f"Gross YES edge:  {edge * 100:+.2f} cents")

        if self.seconds_to_close() <= 60:
            print("WARNING: Final settlement averaging window")