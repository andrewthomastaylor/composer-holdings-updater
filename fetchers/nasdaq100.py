import requests
from tenacity import retry, retry_if_exception_type, stop_after_attempt, wait_fixed

from fetchers import Holding, FetcherValidationError

_URL = "https://api.nasdaq.com/api/quote/list-type/nasdaq100"


# Nasdaq sometimes sends an empty reply that is fine a few seconds later
@retry(
    retry=retry_if_exception_type((FetcherValidationError, requests.ConnectionError, requests.Timeout)),
    stop=stop_after_attempt(3),
    wait=wait_fixed(5),
    reraise=True,
)
def fetch(etf: str, timeout: int = 30) -> list[Holding]:
    """
    Current Nasdaq-100 members from Nasdaq, for QQQ and QQQM. Nasdaq does not publish index
    weights here, so members are weighted by market value, which can differ slightly.
    """
    response = requests.get(
        _URL, headers={"User-Agent": "Mozilla/5.0", "Accept": "application/json"}, timeout=timeout
    )
    response.raise_for_status()
    try:
        rows = response.json()["data"]["data"]["rows"]
        values = {r["symbol"].strip(): float(r["marketCap"].replace(",", "")) for r in rows}
        names = {r["symbol"].strip(): r["companyName"] for r in rows}
    except (ValueError, KeyError, TypeError, AttributeError) as e:
        raise FetcherValidationError(f"Nasdaq-100 list: unexpected response format — {e!r}")

    if not 95 <= len(values) <= 115 or min(values.values()) <= 0:
        raise FetcherValidationError(f"Nasdaq-100 list looks incomplete ({len(values)} members)")

    total = sum(values.values())
    return [Holding(t, names[t], v / total * 100, "NASDAQ") for t, v in values.items()]
