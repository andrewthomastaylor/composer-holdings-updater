import io
import requests
import pandas as pd
from fetchers import Holding, FetcherValidationError

_ARK_FUND_NAMES = {
    "ARKK": "ARK_INNOVATION_ETF_ARKK",
    "ARKW": "ARK_NEXT_GENERATION_INTERNET_ETF_ARKW",
    "ARKG": "ARK_GENOMIC_REVOLUTION_ETF_ARKG",
    "ARKF": "ARK_FINTECH_INNOVATION_ETF_ARKF",
    "ARKQ": "ARK_AUTONOMOUS_TECHNOLOGY_&_ROBOTICS_ETF_ARKQ",
    "ARKX": "ARK_SPACE_EXPLORATION_&_INNOVATION_ETF_ARKX",
    "ARKVX": "ARK_VENTURE_FUND_ARKVX",
}

_BASE = "https://assets.ark-funds.com/fund-documents/funds-etf-csv"


def fetch(etf: str, timeout: int = 30) -> list[Holding]:
    """Fetch holdings for an ARK ETF via their daily CSV download."""
    etf = etf.upper()
    fund_name = _ARK_FUND_NAMES.get(etf)
    if fund_name is None:
        raise FetcherValidationError(
            f"ARK ETF '{etf}' not in known fund list. "
            f"Add it to _ARK_FUND_NAMES in fetchers/ark.py."
        )

    url = f"{_BASE}/{fund_name}_HOLDINGS.csv"
    response = requests.get(url, headers={"User-Agent": "Mozilla/5.0"}, timeout=timeout)
    response.raise_for_status()

    try:
        df = pd.read_csv(io.StringIO(response.text))
    except Exception as e:
        raise FetcherValidationError(f"ARK CSV for {etf}: parse error — {e}")

    # ARK CSV columns: date, fund, company, ticker, cusip, shares, "market value($)", "weight(%)"
    ticker_col = next((c for c in df.columns if c.strip().lower() == "ticker"), None)
    weight_col = next((c for c in df.columns if "weight" in c.lower()), None)
    name_col = next((c for c in df.columns if "company" in c.lower()), None)

    if not ticker_col or not weight_col:
        raise FetcherValidationError(
            f"ARK CSV for {etf}: missing expected columns. Found: {list(df.columns)}"
        )

    df = df.dropna(subset=[ticker_col])
    df = df[df[ticker_col].astype(str).str.strip().ne("")]

    holdings = []
    for _, row in df.iterrows():
        try:
            weight = float(str(row[weight_col]).replace(",", "").replace("%", "").strip())
        except (ValueError, TypeError):
            continue
        if not weight > 0:
            continue
        holdings.append(Holding(
            ticker=str(row[ticker_col]).strip(),
            name=str(row[name_col]).strip() if name_col else "",
            weight=weight,
            exchange_raw="",
        ))

    if not holdings:
        raise FetcherValidationError(f"ARK {etf}: 0 valid holdings after filtering")

    return holdings
