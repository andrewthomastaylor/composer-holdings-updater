import logging
import requests
from fetchers import Holding, FetcherValidationError

logger = logging.getLogger(__name__)

_URL = "https://investor.vanguard.com/vmf/api/{etf}/portfolio-holding/stock"
_PAGE_SIZE = 500
_MAX_PAGES = 40


def fetch(etf: str, timeout: int = 30) -> list[Holding]:
    """Fetch stock holdings for a Vanguard ETF. Vanguard publishes these monthly."""
    etf = etf.upper()
    rows: list[dict] = []
    total = None

    for page in range(_MAX_PAGES):
        response = requests.get(
            _URL.format(etf=etf),
            params={"start": page * _PAGE_SIZE + 1, "count": _PAGE_SIZE},
            headers={"User-Agent": "Mozilla/5.0"},
            timeout=timeout,
        )
        response.raise_for_status()
        try:
            body = response.json()
            total = int(body["size"])
            batch = body["fund"]["entity"]
        except (ValueError, KeyError, TypeError) as e:
            raise FetcherValidationError(
                f"Vanguard holdings for {etf}: unexpected response format — {e!r}"
            )
        rows.extend(batch)
        if not batch or len(rows) >= total:
            break

    # A partial list would look like a wave of removals, so refuse it
    if total is None or len(rows) < total:
        raise FetcherValidationError(
            f"Vanguard holdings for {etf}: incomplete ({len(rows)} of {total} rows)"
        )

    holdings = []
    for row in rows:
        ticker = (row.get("ticker") or "").strip()
        try:
            weight = float(row.get("percentWeight"))
        except (ValueError, TypeError):
            continue
        if not ticker or not weight > 0:
            continue
        isin = (row.get("isin") or "").strip()
        holdings.append(Holding(
            ticker=ticker,
            name=(row.get("longName") or row.get("shortName") or "").strip(),
            weight=weight,
            exchange_raw=f"foreign ISIN {isin[:2]}" if isin and not isin.startswith("US") else "",
        ))

    if not holdings:
        raise FetcherValidationError(f"Vanguard {etf}: 0 valid holdings after filtering")

    return holdings
