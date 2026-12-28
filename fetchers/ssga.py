import io
import logging
import requests
import pandas as pd
from fetchers import Holding, FetcherValidationError

logger = logging.getLogger(__name__)


def fetch(etf: str, timeout: int = 30) -> list[Holding]:
    """Fetch holdings for an SSGA/State Street ETF via their daily XLSX."""
    url = (
        f"https://www.ssga.com/library-content/products/fund-data/etfs/us/"
        f"holdings-daily-us-en-{etf.lower()}.xlsx"
    )

    response = requests.get(url, timeout=timeout)
    response.raise_for_status()

    content = response.content
    df = None
    for skip in range(0, 8):
        try:
            candidate = pd.read_excel(io.BytesIO(content), skiprows=skip, engine="openpyxl")
            cols = [str(c).strip() for c in candidate.columns]
            # The title rows include a "Ticker Symbol:" line, so require a weight column too
            if any("Ticker" in c or "Symbol" in c for c in cols) and any("Weight" in c for c in cols):
                candidate.columns = cols
                df = candidate
                break
        except Exception as e:
            logger.debug(f"SSGA skiprows={skip} probe failed: {e}")
            continue

    if df is None:
        raise FetcherValidationError(
            f"SSGA XLSX for {etf.upper()}: could not locate a row containing 'Ticker' or 'Symbol'"
        )

    ticker_col = next((c for c in df.columns if "Ticker" in c or "Symbol" in c), None)
    name_col = next((c for c in df.columns if c.strip().lower() in ("name", "security name")), None)
    weight_col = next((c for c in df.columns if "Weight" in c), None)

    if not ticker_col or not weight_col:
        raise FetcherValidationError(
            f"SSGA XLSX for {etf.upper()}: missing required columns. Found: {list(df.columns)}"
        )

    df = df.dropna(subset=[ticker_col])
    df = df[df[ticker_col].astype(str).str.strip().ne("")]
    df = df[~df[ticker_col].astype(str).str.strip().isin(["nan", "-"])]
    currency_col = next((c for c in df.columns if "Currency" in c), None)

    holdings = []
    for _, row in df.iterrows():
        try:
            weight = float(str(row[weight_col]).replace(",", "").replace("%", "").strip())
        except (ValueError, TypeError):
            continue
        if not weight > 0:
            continue
        currency = str(row[currency_col]).strip() if currency_col else ""
        name = str(row[name_col]).strip() if name_col else ""
        holdings.append(Holding(
            ticker=str(row[ticker_col]).strip(),
            name=name,
            weight=weight,
            # No exchange in the SSGA file; a non-USD line is a foreign listing
            exchange_raw=f"foreign currency {currency}" if currency not in ("", "nan", "-", "USD") else "",
        ))

    if not holdings:
        raise FetcherValidationError(f"SSGA {etf.upper()}: 0 valid holdings after filtering")

    return holdings
