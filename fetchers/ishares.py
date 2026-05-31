import io
import logging
import requests
import pandas as pd
from fetchers import Holding, FetcherValidationError

logger = logging.getLogger(__name__)

# Fast-path cache — populated at startup and by discovery
ISHARES_PRODUCT_IDS: dict[str, str] = {
    # Broad market
    "IWM": "239726",
    "IWB": "239707",
    "IWD": "239708",
    "IWF": "239709",
    "IWN": "239719",
    "IWO": "239720",
    "IVV": "239725",
    "IJH": "239765",
    "IJR": "239774",
    # Factor
    "MTUM": "251614",
    "QUAL": "251616",
    "VLUE": "251615",
    "SIZE": "251617",
    "USMV": "239695",
    # International
    "EFA": "239623",
    "EEM": "239637",
    "EFV": "239628",
    "EFG": "239624",
}

# Fixed legacy timestamp in the iShares CSV URL — value does not affect response
_ISHARES_TIMESTAMP = "1467271812596"
_SEARCH_URL = "https://www.ishares.com/us/util/qfs"


def _discover_product_id(etf: str, timeout: int = 30) -> str:
    """Look up iShares product ID for an unknown ETF via their search API."""
    params = {
        "format": "json",
        "productView": "etf",
        "type": "fund",
        "name": etf,
    }
    headers = {"User-Agent": "Mozilla/5.0"}
    try:
        resp = requests.get(_SEARCH_URL, params=params, headers=headers, timeout=timeout)
        resp.raise_for_status()
        results = resp.json()
        # results is a list; find exact ticker match in productPageUrl
        for item in results:
            url = item.get("productPageUrl", "")
            # URL shape: /us/products/{productId}/{ticker}/...
            parts = url.strip("/").split("/")
            if len(parts) >= 4 and parts[3].upper() == etf.upper():
                product_id = parts[2]
                ISHARES_PRODUCT_IDS[etf.upper()] = product_id
                logger.info(f"Discovered iShares product ID for {etf}: {product_id}")
                return product_id
    except FetcherValidationError:
        raise
    except Exception as e:
        logger.debug(f"iShares product ID discovery failed for {etf}: {e}")

    raise FetcherValidationError(
        f"Could not find iShares product ID for '{etf}'. "
        f"It may not be an iShares ETF or the search API is unavailable."
    )


def fetch(etf: str, timeout: int = 30) -> list[Holding]:
    """Fetch holdings for any iShares ETF via their CSV download endpoint."""
    etf = etf.upper()
    product_id = ISHARES_PRODUCT_IDS.get(etf) or _discover_product_id(etf, timeout)

    url = (
        f"https://www.ishares.com/us/products/{product_id}/"
        f"{etf}/{_ISHARES_TIMESTAMP}.ajax"
    )
    params = {"tab": "holdings", "fileType": "csv"}
    headers = {"User-Agent": "Mozilla/5.0"}

    response = requests.get(url, params=params, headers=headers, timeout=timeout)
    response.raise_for_status()

    lines = response.text.splitlines()
    header_idx = None
    for i, line in enumerate(lines[:25]):
        if "Ticker" in line and "Name" in line and "Weight" in line:
            header_idx = i
            break

    if header_idx is None:
        raise FetcherValidationError(f"iShares CSV for {etf}: could not find header row")

    content = "\n".join(lines[header_idx:])
    try:
        df = pd.read_csv(io.StringIO(content))
    except Exception as e:
        raise FetcherValidationError(f"iShares CSV for {etf}: parse error — {e}")

    weight_col = next((c for c in df.columns if "Weight" in c), None)
    if weight_col is None or "Ticker" not in df.columns:
        raise FetcherValidationError(
            f"iShares CSV for {etf}: missing Ticker or Weight column. Columns: {list(df.columns)}"
        )

    df = df.dropna(subset=["Ticker"])
    df = df[df["Ticker"].astype(str).str.strip().ne("")]
    df = df[df["Ticker"].astype(str).str.strip().ne("-")]
    if "Asset Class" in df.columns:
        df = df[~df["Asset Class"].astype(str).str.contains(
            "Cash|Futures|Forward", case=False, na=False
        )]

    holdings = []
    for _, row in df.iterrows():
        try:
            weight = float(str(row[weight_col]).replace(",", ""))
        except (ValueError, TypeError):
            continue
        if weight <= 0:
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
