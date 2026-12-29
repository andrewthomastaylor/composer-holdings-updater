import logging
from typing import Optional
import yfinance as yf
from fetchers import FetcherValidationError

logger = logging.getLogger(__name__)

_cache: dict[str, str] = {}

_SUPPORTED_DIRECT = {"ishares", "ssga", "vanguard", "ark", "proshares", "globalx", "vaneck"}

_FAMILY_MAP = {
    "ishares": "ishares",
    "blackrock": "ishares",
    "spdr": "ssga",
    "state street": "ssga",
    "vanguard": "vanguard",
    "ark investment": "ark",
    "ark etf": "ark",
    "proshares": "proshares",
    "profunds": "proshares",
    "global x": "globalx",
    "vaneck": "vaneck",
}


# Funds that track an index whose members are published directly
_INDEX_FUNDS = {"QQQ": "nasdaq100", "QQQM": "nasdaq100"}


def detect_provider(etf: str) -> str:
    """
    Detect ETF provider from yfinance fund family metadata.
    Falls back to SEC EDGAR for any unrecognised provider.
    Results are cached in-process.
    """
    key = etf.upper()
    if key in _INDEX_FUNDS:
        return _INDEX_FUNDS[key]
    if key in _cache:
        return _cache[key]

    try:
        info = yf.Ticker(etf).get_info()
    except Exception as e:
        logger.warning(f"yfinance lookup failed for '{etf}': {e} — using EDGAR fallback")
        _cache[key] = "edgar"
        return "edgar"

    fund_family = (info.get("fundFamily") or "").lower()

    for family_key, provider in _FAMILY_MAP.items():
        if family_key in fund_family:
            _cache[key] = provider
            logger.info(f"Detected '{etf}' → {provider} (fundFamily: {info.get('fundFamily')})")
            return provider

    # Unknown provider — use EDGAR universal fallback
    logger.warning(
        f"Provider '{info.get('fundFamily', 'unknown')}' for '{etf}' not directly supported — "
        f"using SEC EDGAR fallback (60-day lag)"
    )
    _cache[key] = "edgar"
    return "edgar"
