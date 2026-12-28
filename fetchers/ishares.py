import io
import logging
import requests
import pandas as pd
from fetchers import Holding, FetcherValidationError

logger = logging.getLogger(__name__)

_BASE = "https://www.ishares.com"
_HEADERS = {"User-Agent": "Mozilla/5.0"}
_SCREENER_URL = f"{_BASE}/us/product-screener/product-screener-v3.1.jsn"
_SCREENER_PARAMS = {
    "dcrPath": (
        "/templatedata/config/product-screener-v3/data/en/us-ishares/"
        "ishares-product-screener-backend-config"
    ),
    "siteEntryPassthrough": "true",
}

# ticker -> product page path, loaded once per run from iShares' own product list.
# Product IDs are deliberately not hardcoded: a wrong ID silently returns another fund.
_product_pages: dict[str, str] = {}


def _product_page(etf: str, timeout: int) -> str:
    if not _product_pages:
        response = requests.get(
            _SCREENER_URL, params=_SCREENER_PARAMS, headers=_HEADERS, timeout=timeout
        )
        response.raise_for_status()
        try:
            for product in response.json().values():
                ticker, page = product.get("localExchangeTicker"), product.get("productPageUrl")
                if ticker and page:
                    _product_pages[ticker.upper()] = page
        except (ValueError, AttributeError) as e:
            raise FetcherValidationError(f"iShares product list: unexpected format — {e}")

    page = _product_pages.get(etf)
    if page is None:
        raise FetcherValidationError(
            f"Could not find iShares product ID for '{etf}'. It may not be an iShares ETF."
        )
    return page


def fetch(etf: str, timeout: int = 30) -> list[Holding]:
    """Fetch holdings for any iShares ETF via the CSV linked from its product page."""
    etf = etf.upper()
    url = f"{_BASE}{_product_page(etf, timeout)}/latest-holdings.csv"

    response = requests.get(url, headers=_HEADERS, timeout=timeout)
    response.raise_for_status()

    lines = response.content.decode("utf-8-sig", errors="replace").splitlines()
    header_idx = None
    for i, line in enumerate(lines[:25]):
        if "Ticker" in line and "Name" in line and "Weight" in line:
            header_idx = i
            break

    if header_idx is None:
        raise FetcherValidationError(f"iShares CSV for {etf}: could not find header row")

    content = "\n".join(lines[header_idx:])
    try:
        # keep_default_na=False: "NA" is a real ticker, not a missing value
        df = pd.read_csv(io.StringIO(content), keep_default_na=False, dtype=str)
    except Exception as e:
        raise FetcherValidationError(f"iShares CSV for {etf}: parse error — {e}")

    # Some funds publish "Weight (%)", others "Notional Weight" and "Market Weight"
    weight_col = next(
        (c for c in ("Weight (%)", "Market Weight") if c in df.columns),
        next((c for c in df.columns if "Weight" in c), None),
    )
    if weight_col is None or "Ticker" not in df.columns:
        raise FetcherValidationError(
            f"iShares CSV for {etf}: missing Ticker or Weight column. Columns: {list(df.columns)}"
        )

    df = df[~df["Ticker"].str.strip().isin(["", "-"])]
    if "Asset Class" in df.columns:
        df = df[~df["Asset Class"].str.contains(
            "Cash|Futures|Forward|FX|Money Market", case=False, na=False
        )]

    holdings = []
    for _, row in df.iterrows():
        try:
            weight = float(str(row[weight_col]).replace(",", ""))
        except (ValueError, TypeError):
            continue
        if not weight > 0:
            continue
        holdings.append(Holding(
            ticker=str(row["Ticker"]).strip(),
            name=str(row.get("Name", "")).strip(),
            weight=weight,
            exchange_raw=str(row.get("Exchange", "")).strip(),
        ))

    if not holdings:
        raise FetcherValidationError(f"iShares {etf}: 0 valid holdings after filtering")

    return holdings
