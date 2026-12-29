"""Trading activity and length of price history, from Alpaca's daily prices."""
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

    def too_new(self, tickers: list[str], days: int, timeout: int = 30) -> list[str]:
        """Tickers with fewer than `days` days of prices, so they cannot be ranked over them."""
        calendar_days = days * 3 // 2 + 15  # allows for weekends and holidays
        size = max(1, 10000 // calendar_days)
        short = []
        for i in range(0, len(tickers), size):
            batch = tickers[i:i + size]
            bars = self._bars(batch, calendar_days, timeout)
            short += [t for t in batch if len(bars.get(t) or []) < days]
        return short

    def _bars(self, tickers: list[str], calendar_days: int, timeout: int) -> dict[str, list]:
        # End yesterday: the free plan does not include the last 15 minutes of trading
        params = {
            "symbols": ",".join(tickers),
            "timeframe": "1Day",
            "start": (date.today() - timedelta(days=calendar_days)).isoformat(),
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
            raise LiquidityError(f"Could not get price history: {e}")
        if body.get("next_page_token"):
            raise LiquidityError("Price history response was incomplete")
        return bars

    def _load(self, tickers: list[str], timeout: int) -> None:
        bars = self._bars(tickers, _DAYS, timeout)
        missing = [t for t in tickers if not bars.get(t)]
        if missing:
            raise LiquidityError(f"No trading volume for {', '.join(missing)}")
        for t in tickers:
            self._cache[t] = sum(b["v"] * b["c"] for b in bars[t]) / len(bars[t])
