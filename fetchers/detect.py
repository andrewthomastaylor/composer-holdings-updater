import logging
from typing import Optional
import yfinance as yf
from fetchers import FetcherValidationError

logger = logging.getLogger(__name__)

_cache: dict[str, str] = {}

_SUPPORTED = {"ishares", "ssga", "vanguard"}

_FAMILY_MAP = {
    "ishares": "ishares",
    "blackrock": "ishares",
    "spdr": "ssga",
    "state street": "ssga",
    "vanguard": "vanguard",
}


def detect_provider(etf: str) -> str:
    """Detect ETF provider from yfinance fund family metadata. Results are cached."""
    key = etf.upper()
    if key in _cache:
        return _cache[key]

    try:
        info = yf.Ticker(etf).get_info()
    except Exception as e:
        raise FetcherValidationError(f"Could not look up '{etf}' via yfinance: {e}")

    fund_family = (info.get("fundFamily") or "").lower()

    for family_key, provider in _FAMILY_MAP.items():
        if family_key in fund_family:
            _cache[key] = provider
            logger.info(f"Detected '{etf}' → {provider} (fundFamily: {info.get('fundFamily')})")
            return provider

    raise FetcherValidationError(
        f"ETF '{etf}' has fund family '{info.get('fundFamily', 'unknown')}' "
        f"which is not yet supported. Supported providers: iShares, SSGA/SPDR, Vanguard."
    )
