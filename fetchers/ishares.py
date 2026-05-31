import io
import requests
import pandas as pd
from fetchers import Holding, FetcherValidationError

ISHARES_PRODUCT_IDS = {
    # Broad market
    "IWM": "239726",   # Russell 2000
    "IWB": "239707",   # Russell 1000
    "IWD": "239708",   # Russell 1000 Value
    "IWF": "239709",   # Russell 1000 Growth
    "IWN": "239719",   # Russell 2000 Value
    "IWO": "239720",   # Russell 2000 Growth
    "IVV": "239725",   # S&P 500
    "IJH": "239765",   # S&P MidCap 400
    "IJR": "239774",   # S&P SmallCap 600
    # Factor ETFs
    "MTUM": "251614",  # MSCI USA Momentum Factor
    "QUAL": "251616",  # MSCI USA Quality Factor
    "VLUE": "251615",  # MSCI USA Value Factor
    "SIZE": "251617",  # MSCI USA Size Factor
    "USMV": "239695",  # MSCI Min Vol USA
    # International
    "EFA": "239623",   # MSCI EAFE
    "EEM": "239637",   # MSCI Emerging Markets
    "EFV": "239628",   # MSCI EAFE Value
    "EFG": "239624",   # MSCI EAFE Growth
}

# Fixed legacy timestamp in the iShares CSV URL path — value does not affect the response
_ISHARES_TIMESTAMP = "1467271812596"


def fetch(etf: str, timeout: int = 30) -> list[Holding]:
    """Fetch holdings for an iShares ETF via their CSV download endpoint."""
    etf = etf.upper()
    product_id = ISHARES_PRODUCT_IDS.get(etf)
    if product_id is None:
        raise FetcherValidationError(
            f"iShares product ID not configured for '{etf}'. "
            f"Add it to ISHARES_PRODUCT_IDS in fetchers/ishares.py."
        )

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

    # Drop non-equity rows (cash, futures, etc.)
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
