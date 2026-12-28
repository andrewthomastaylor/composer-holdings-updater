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
        # Title and as-of date come before the header row. Data rows end with an extra
        # comma, so index_col=False is needed to stop pandas shifting every column.
        lines = response.text.splitlines()
        start = next((i for i, l in enumerate(lines[:20]) if "Fund Ticker" in l), 0)
        df = pd.read_csv(io.StringIO("\n".join(lines[start:])), index_col=False)
    except Exception as e:
        raise FetcherValidationError(f"ProShares bulk CSV: parse error — {e}")

    # Normalize column names
    df.columns = [c.strip() for c in df.columns]

    fund_col = next((c for c in df.columns if "fund" in c.lower() and "ticker" in c.lower()), None)
    ticker_col = next((c for c in df.columns if c.lower() in ("security ticker", "ticker") and "fund" not in c.lower()), None)
    name_col = next((c for c in df.columns if "description" in c.lower() or "security description" in c.lower()), None)
    value_col = next((c for c in df.columns if "market value" in c.lower()), None)

    if not fund_col or not ticker_col or not value_col:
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

    # The file has no weight column, so derive weights from market values
    values = pd.to_numeric(
        fund_rows[value_col].astype(str).str.replace(",", ""), errors="coerce"
    ).fillna(0)
    total = values.sum()

    holdings = []
    for (_, row), value in zip(fund_rows.iterrows(), values):
        t = str(row[ticker_col]).strip()
        if not t or t.lower() == "nan" or value <= 0:
            continue
        name = str(row[name_col]).strip() if name_col else ""
        if "MNY MKT" in name.upper() or "MONEY MARKET" in name.upper():
            continue  # cash held in ProShares' own money market ETF
        weight = float(value / total * 100)
        holdings.append(Holding(
            ticker=t,
            name=name,
            weight=weight,
            exchange_raw="",
        ))

    if not holdings:
        raise FetcherValidationError(f"ProShares {etf}: 0 valid holdings after filtering")

    return holdings
