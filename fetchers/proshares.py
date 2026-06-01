import io
import requests
import pandas as pd
from fetchers import Holding, FetcherValidationError

_BULK_URL = "https://accounts.profunds.com/etfdata/psdlyhld.csv"


def fetch(etf: str, timeout: int = 30) -> list[Holding]:
    """Fetch holdings for a ProShares ETF from their daily bulk holdings CSV."""
    response = requests.get(_BULK_URL, headers={"User-Agent": "Mozilla/5.0"}, timeout=timeout)
    response.raise_for_status()

    try:
        df = pd.read_csv(io.StringIO(response.text))
    except Exception as e:
        raise FetcherValidationError(f"ProShares bulk CSV: parse error — {e}")

    # Normalize column names
    df.columns = [c.strip() for c in df.columns]

    fund_col = next((c for c in df.columns if "fund" in c.lower() and "ticker" in c.lower()), None)
    ticker_col = next((c for c in df.columns if c.lower() in ("security ticker", "ticker") and "fund" not in c.lower()), None)
    name_col = next((c for c in df.columns if "description" in c.lower() or "security description" in c.lower()), None)
    value_col = next((c for c in df.columns if "market value" in c.lower()), None)

    if not fund_col or not ticker_col:
        raise FetcherValidationError(
            f"ProShares bulk CSV: unexpected columns. Found: {list(df.columns)}"
        )

    # Filter to requested fund
    fund_rows = df[df[fund_col].astype(str).str.upper() == etf.upper()]
    if fund_rows.empty:
        raise FetcherValidationError(
            f"ProShares bulk CSV: ticker '{etf}' not found. "
            f"It may not be a ProShares ETF."
        )

    # Compute weights from market values if no weight column
    total = fund_rows[value_col].apply(
        lambda x: float(str(x).replace(",", "")) if pd.notna(x) else 0
    ).sum() if value_col else 0

    holdings = []
    for _, row in fund_rows.iterrows():
        t = str(row[ticker_col]).strip()
        if not t or t.lower() in ("nan", ""):
            continue
        if value_col and total > 0:
            try:
                val = float(str(row[value_col]).replace(",", ""))
                weight = (val / total) * 100
            except (ValueError, TypeError):
                weight = 0.0
        else:
            weight = 0.0
        holdings.append(Holding(
            ticker=t,
            name=str(row[name_col]).strip() if name_col else "",
            weight=weight,
            exchange_raw="",
        ))

    if not holdings:
        raise FetcherValidationError(f"ProShares {etf}: 0 valid holdings after filtering")

    return holdings
