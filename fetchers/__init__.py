import logging
from dataclasses import dataclass

logger = logging.getLogger(__name__)


class FetcherValidationError(Exception):
    """Raised when a fetcher returns 0 rows or malformed data."""


@dataclass
class Holding:
    ticker: str
    name: str
    weight: float   # percentage, e.g. 14.05 for 14.05%
    exchange_raw: str


def get_fetcher(etf: str):
    """Auto-detect ETF provider and return the appropriate fetch function."""
    from fetchers.detect import detect_provider
    provider = detect_provider(etf)

    if provider == "ishares":
        from fetchers.ishares import fetch as _fetch
    elif provider == "ssga":
        from fetchers.ssga import fetch as _fetch
    elif provider == "vanguard":
        from fetchers.vanguard import fetch as _fetch
    elif provider == "ark":
        from fetchers.ark import fetch as _fetch
    elif provider == "proshares":
        from fetchers.proshares import fetch as _fetch
    elif provider == "globalx":
        from fetchers.globalx import fetch as _fetch
    elif provider == "vaneck":
        from fetchers.vaneck import fetch as _fetch
    elif provider == "nasdaq100":
        from fetchers.nasdaq100 import fetch as _fetch
    elif provider == "edgar":
        from fetchers.edgar import fetch as _fetch
    else:
        raise FetcherValidationError(f"No fetcher implementation for provider '{provider}'")
    return _fetch
