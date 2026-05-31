import logging
from dataclasses import dataclass
from typing import Optional

import requests
from tenacity import retry, stop_after_attempt, wait_exponential, retry_if_exception

from fetchers import Holding

logger = logging.getLogger(__name__)

# Paper and live endpoints return the same asset universe; paper URL avoids any live-trading side effects
_ALPACA_ASSETS_URL = "https://paper-api.alpaca.markets/v2/assets"
_FOREIGN_EXCHANGE_HINTS = ("NYSE", "NASDAQ", "BATS", "CBOE", "ARCX", "ARCA", "IEXG")


class AlpacaAuthError(Exception):
    pass


@dataclass
class ResolvedTicker:
    ticker: str
    name: str
    exchange: str       # Alpaca canonical exchange string
    source_etf: str
    substituted: bool   # True when foreign-origin holding found via same US ticker


def _is_us_exchange(exchange_raw: str) -> bool:
    if not exchange_raw:
        return True  # unknown origin — don't flag as foreign
    return any(hint in exchange_raw.upper() for hint in _FOREIGN_EXCHANGE_HINTS)


def _is_transient_error(exc: BaseException) -> bool:
    """Return True only for 5xx server errors; don't retry on 4xx client errors."""
    return (
        isinstance(exc, requests.HTTPError)
        and exc.response is not None
        and exc.response.status_code >= 500
    )


@retry(
    retry=retry_if_exception(_is_transient_error),
    stop=stop_after_attempt(3),
    wait=wait_exponential(multiplier=1, min=2, max=10),
    reraise=True,
)
def _bulk_fetch(api_key: str, api_secret: str, timeout: int = 30) -> dict[str, dict]:
    headers = {
        "APCA-API-KEY-ID": api_key,
        "APCA-API-SECRET-KEY": api_secret,
    }
    params = {"status": "active", "asset_class": "us_equity"}
    response = requests.get(_ALPACA_ASSETS_URL, headers=headers, params=params, timeout=timeout)

    if response.status_code in (401, 403):
        raise AlpacaAuthError(f"Alpaca auth failed ({response.status_code})")

    response.raise_for_status()
    return {a["symbol"]: a for a in response.json() if a.get("tradable")}


class Resolver:
    def __init__(self, api_key: str, api_secret: str):
        self._api_key = api_key
        self._api_secret = api_secret
        self._cache: Optional[dict[str, dict]] = None

    def _get_cache(self) -> dict[str, dict]:
        if self._cache is None:
            logger.info("Fetching Alpaca tradeable asset list (one-time cache)...")
            self._cache = _bulk_fetch(self._api_key, self._api_secret)
            logger.info(f"Loaded {len(self._cache)} tradeable US equities")
        return self._cache

    def resolve(self, holdings: list[Holding], source_etf: str) -> tuple[list[ResolvedTicker], list[str]]:
        """
        Resolve ETF holdings to US-tradeable tickers.
        Returns (resolved_list, skip_log_lines).
        """
        cache = self._get_cache()
        resolved = []
        skip_lines = []

        for holding in holdings:
            ticker = holding.ticker.upper()
            asset = cache.get(ticker)

            if asset:
                foreign_origin = not _is_us_exchange(holding.exchange_raw)
                if foreign_origin:
                    skip_lines.append(
                        f"{source_etf} | {ticker} | {holding.name} | "
                        f"foreign origin ({holding.exchange_raw}), trades as ADR in US → substituted"
                    )
                resolved.append(ResolvedTicker(
                    ticker=asset["symbol"],
                    name=asset.get("name", holding.name),
                    exchange=asset.get("exchange", ""),
                    source_etf=source_etf,
                    substituted=foreign_origin,
                ))
            else:
                skip_lines.append(
                    f"{source_etf} | {ticker} | {holding.name} | no US listing → skipped"
                )

        return resolved, skip_lines
