from dataclasses import dataclass


class FetcherValidationError(Exception):
    """Raised when a fetcher returns 0 rows or malformed data."""


@dataclass
class Holding:
    ticker: str
    name: str
    weight: float   # percentage, e.g. 14.05 for 14.05%
    exchange_raw: str  # raw exchange string from provider


PROVIDER_MAP = {
    # iShares (BlackRock)
    "IWM": "ishares",
    "MTUM": "ishares",
    "EFA": "ishares",
    "EEM": "ishares",
    "IJR": "ishares",
    "IVV": "ishares",
    # State Street / SSGA
    "SPY": "ssga",
    "XLC": "ssga",
    "XLF": "ssga",
    "XLK": "ssga",
    "XLE": "ssga",
    "XLV": "ssga",
    "XLI": "ssga",
    "XLY": "ssga",
    "XLP": "ssga",
    "XLU": "ssga",
    "XLB": "ssga",
    "XLRE": "ssga",
    # Vanguard
    "VTI": "vanguard",
    "VGK": "vanguard",
    "VWO": "vanguard",
    "VO": "vanguard",
    "VB": "vanguard",
    "VEA": "vanguard",
}


def get_fetcher(etf: str):
    """Return the fetch function for the given ETF ticker. Raises ValueError for unknown ETFs."""
    provider = PROVIDER_MAP.get(etf.upper())
    if provider is None:
        raise ValueError(
            f"Unknown ETF '{etf}'. Add it to PROVIDER_MAP in fetchers/__init__.py "
            f"with its provider ('ishares', 'ssga', or 'vanguard')."
        )
    if provider == "ishares":
        from fetchers.ishares import fetch as _fetch
    elif provider == "ssga":
        from fetchers.ssga import fetch as _fetch
    elif provider == "vanguard":
        from fetchers.vanguard import fetch as _fetch
    else:
        raise ValueError(f"No fetcher implementation for provider '{provider}'")
    return _fetch
