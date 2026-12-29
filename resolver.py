import logging
import re
from dataclasses import dataclass
from typing import Optional

import requests
from tenacity import retry, stop_after_attempt, wait_exponential, retry_if_exception

from fetchers import Holding

logger = logging.getLogger(__name__)

# Paper and live endpoints return the same asset universe; paper URL avoids any live-trading side effects
_ALPACA_ASSETS_URL = "https://paper-api.alpaca.markets/v2/assets"
_US_EXCHANGE_HINTS = (
    "NYSE", "NEW YORK STOCK", "NASDAQ", "BATS", "CBOE", "ARCX", "ARCA", "IEXG", "NNQS",
)
# European venues whose names contain a US exchange's name, e.g. "Nyse Euronext - Euronext Paris"
_FOREIGN_EXCHANGE_HINTS = ("EURONEXT", "OMX", "NORDIC")
_UNKNOWN_EXCHANGES = ("", "-", "NAN")

# Words too common in company names to show that two names are the same company
_GENERIC_NAME_WORDS = frozenset(
    "the of and inc corp corporation co company plc nv sa ag se ab asa spa ltd limited lp llc "
    "class cl common stock ordinary shares share adr ads sponsored unsponsored american "
    "depositary receipt receipts each representing new par registered reg holding holdings "
    "group international global technologies technology bank banco financial services "
    "industries energy pharmaceuticals systems".split()
)


class AlpacaAuthError(Exception):
    pass


@dataclass
class ResolvedTicker:
    ticker: str
    name: str
    exchange: str       # Alpaca canonical exchange string
    source_etf: str
    substituted: bool   # True when foreign-origin holding found via same US ticker
    weight: float = 0.0


def _is_us_exchange(exchange_raw: str) -> bool:
    exchange = exchange_raw.strip().upper()
    if exchange in _UNKNOWN_EXCHANGES or exchange.startswith("NO MARKET"):
        return True  # unknown origin — don't flag as foreign
    if any(hint in exchange for hint in _FOREIGN_EXCHANGE_HINTS):
        return False
    return any(hint in exchange for hint in _US_EXCHANGE_HINTS)


def _name_words(name: str) -> set[str]:
    words = re.sub(r"[^a-z0-9]+", " ", name.lower().replace("'", "").replace(".", "")).split()
    return {w for w in words if len(w) > 1 and w not in _GENERIC_NAME_WORDS}


def _same_company(a: str, b: str) -> bool:
    return bool(_name_words(a) & _name_words(b))


def _find_asset(cache: dict[str, dict], holding: Holding) -> Optional[dict]:
    """
    Look up a holding, allowing for how each provider writes share classes:
    Alpaca uses BRK.B; providers use "BRK B", BRK/B, BRK-B or BRKB.
    """
    ticker = holding.ticker.strip().upper()
    if ticker in cache:
        return cache[ticker]
    dotted = re.sub(r"[ /-]([A-Z])$", r".\1", ticker)
    if dotted in cache:
        return cache[dotted]
    if re.fullmatch(r"[A-Z]{2,4}[AB]", ticker):
        asset = cache.get(f"{ticker[:-1]}.{ticker[-1]}")
        if asset and _same_company(holding.name, asset.get("name", "")):
            return asset
    return None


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

    def tradeable(self) -> set[str]:
        """Every ticker that can be traded."""
        return set(self._get_cache())

    def resolve(self, holdings: list[Holding], source_etf: str) -> tuple[list[ResolvedTicker], list[str]]:
        """
        Resolve ETF holdings to US-tradeable tickers.
        Returns (resolved_list, skip_log_lines).
        """
        cache = self._get_cache()
        resolved: dict[str, ResolvedTicker] = {}
        skip_lines = []

        for holding in holdings:
            ticker = holding.ticker.upper()
            asset = _find_asset(cache, holding)

            if asset:
                foreign_origin = not _is_us_exchange(holding.exchange_raw)
                if foreign_origin and not _same_company(holding.name, asset.get("name", "")):
                    # e.g. Roche is ROP in Zurich, but ROP in the US is Roper Technologies
                    skip_lines.append(
                        f"{source_etf} | {ticker} | {holding.name} | US ticker belongs to a "
                        f"different company ({asset.get('name', '')}) → skipped"
                    )
                    continue
                if asset["symbol"] in resolved:  # same security on two lines
                    resolved[asset["symbol"]].weight += holding.weight
                    continue
                if foreign_origin:
                    skip_lines.append(
                        f"{source_etf} | {ticker} | {holding.name} | "
                        f"foreign origin ({holding.exchange_raw}), trades as ADR in US → substituted"
                    )
                resolved[asset["symbol"]] = ResolvedTicker(
                    ticker=asset["symbol"],
                    name=asset.get("name", holding.name),
                    exchange=asset.get("exchange", ""),
                    source_etf=source_etf,
                    substituted=foreign_origin,
                    weight=holding.weight,
                )
            else:
                skip_lines.append(
                    f"{source_etf} | {ticker} | {holding.name} | no US listing → skipped"
                )

        return list(resolved.values()), skip_lines
