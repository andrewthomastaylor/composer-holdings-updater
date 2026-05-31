import io
import logging
import requests
import pandas as pd
from fetchers import Holding, FetcherValidationError

logger = logging.getLogger(__name__)

_VANGUARD_URL = "https://advisors.vanguard.com/web/ecs/docs/list-view"


def fetch(etf: str, timeout: int = 30) -> list[Holding]:
    """Fetch holdings for a Vanguard ETF via their CSV holdings endpoint."""
    params = {"docId": "holdings", "ticker": etf.upper(), "reportDate": ""}
    headers = {"User-Agent": "Mozilla/5.0"}

    response = requests.get(
        _VANGUARD_URL,
        params=params,
        headers=headers,
        timeout=timeout,
        allow_redirects=True,
    )
    response.raise_for_status()

    df = None
    for skip in range(0, 5):
        try:
            candidate = pd.read_csv(io.StringIO(response.text), skiprows=skip)
            if "Ticker" in candidate.columns:
                df = candidate
                break
        except Exception as e:
            logger.debug(f"Vanguard skiprows={skip} probe failed: {e}")
            continue

    if df is None or "Ticker" not in df.columns:
        raise FetcherValidationError(
            f"Vanguard CSV for {etf.upper()}: 'Ticker' column not found. "
            f"The URL or format may have changed — verify manually."
        )

    weight_col = next(
        (c for c in df.columns if "%" in c or "weight" in c.lower() or "net assets" in c.lower()),
        None,
    )
    if weight_col is None:
        raise FetcherValidationError(
            f"Vanguard CSV for {etf.upper()}: no weight column found. Columns: {list(df.columns)}"
        )

    name_col = next(
        (c for c in df.columns if "description" in c.lower() or "name" in c.lower()),
        None,
    )

    df = df.dropna(subset=["Ticker"])
    df = df[df["Ticker"].astype(str).str.strip().ne("")]

    holdings = []
    for _, row in df.iterrows():
        try:
            weight = float(str(row[weight_col]).replace(",", "").replace("%", "").strip())
        except (ValueError, TypeError):
            continue
        if weight <= 0:
            continue
        name = str(row[name_col]).strip() if name_col else ""
        holdings.append(Holding(
            ticker=str(row["Ticker"]).strip(),
            name=name,
            weight=weight,
            exchange_raw="",
        ))

    if not holdings:
        raise FetcherValidationError(f"Vanguard {etf.upper()}: 0 valid holdings after filtering")

    return holdings
