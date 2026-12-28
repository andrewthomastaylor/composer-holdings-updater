"""Ranks tickers by how actively they trade, using Alpaca's daily price history."""
from datetime import date, timedelta

import requests

_URL = "https://data.alpaca.markets/v2/stocks/bars"
_DAYS = 30


class LiquidityError(Exception):
    pass


class Liquidity:
    def __init__(self, api_key: str, api_secret: str):
        self._headers = {"APCA-API-KEY-ID": api_key, "APCA-API-SECRET-KEY": api_secret}
        self._cache: dict[str, float] = {}

    def dollar_volume(self, tickers: list[str], timeout: int = 30) -> dict[str, float]:
        """Average daily dollar volume over the last month. Raises LiquidityError if unknown."""
        needed = sorted(set(tickers) - self._cache.keys())
        for i in range(0, len(needed), 100):
            self._load(needed[i:i + 100], timeout)
        return {t: self._cache[t] for t in tickers}

    def _load(self, tickers: list[str], timeout: int) -> None:
        # End yesterday: the free plan does not include the last 15 minutes of trading
        params = {
            "symbols": ",".join(tickers),
            "timeframe": "1Day",
            "start": (date.today() - timedelta(days=_DAYS)).isoformat(),
            "end": (date.today() - timedelta(days=1)).isoformat(),
            "feed": "sip",
            "limit": 10000,
        }
        try:
            response = requests.get(_URL, headers=self._headers, params=params, timeout=timeout)
            response.raise_for_status()
            body = response.json()
            bars = body["bars"] or {}
        except (requests.RequestException, ValueError, KeyError, TypeError) as e:
            raise LiquidityError(f"Could not get trading volume: {e}")
        if body.get("next_page_token"):
            raise LiquidityError("Trading volume response was incomplete")

        missing = [t for t in tickers if not bars.get(t)]
        if missing:
            raise LiquidityError(f"No trading volume for {', '.join(missing)}")
        for t in tickers:
            self._cache[t] = sum(b["v"] * b["c"] for b in bars[t]) / len(bars[t])
