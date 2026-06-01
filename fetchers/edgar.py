import logging
import os
from fetchers import Holding, FetcherValidationError

logger = logging.getLogger(__name__)


def fetch(etf: str, timeout: int = 30) -> list[Holding]:
    """
    Universal fallback: fetch ETF holdings via SEC EDGAR N-PORT filings.
    Data lag: ~60 days. Requires EDGAR_IDENTITY in environment.
    Works for any US-registered ETF.
    """
    try:
        from edgar import Company, set_identity
    except ImportError:
        raise FetcherValidationError(
            "edgartools not installed. Run: pip install edgartools"
        )

    identity = os.getenv("EDGAR_IDENTITY")
    if not identity:
        raise FetcherValidationError(
            "EDGAR_IDENTITY not set. Add 'Your Name your@email.com' to .env"
        )

    set_identity(identity)

    try:
        company = Company(etf)
        filings = company.get_filings(form="NPORT-P")
        if not filings:
            raise FetcherValidationError(f"No N-PORT filings found for '{etf}' on SEC EDGAR")

        nport = filings[0].obj()
        investments = nport.investments
    except FetcherValidationError:
        raise
    except Exception as e:
        raise FetcherValidationError(
            f"SEC EDGAR lookup failed for '{etf}': {e}. "
            f"Note: EDGAR data has a ~60 day lag."
        )

    if investments is None or len(investments) == 0:
        raise FetcherValidationError(f"EDGAR N-PORT for '{etf}': 0 holdings found")

    # investments is a DataFrame with columns including ticker/name/pctVal
    ticker_col = next((c for c in investments.columns if "ticker" in c.lower()), None)
    name_col = next((c for c in investments.columns if "name" in c.lower()), None)
    weight_col = next((c for c in investments.columns if "pct" in c.lower() or "weight" in c.lower()), None)

    if not ticker_col or not weight_col:
        raise FetcherValidationError(
            f"EDGAR N-PORT for '{etf}': unexpected columns. Found: {list(investments.columns)}"
        )

    logger.warning(
        f"Using SEC EDGAR fallback for '{etf}' — data may be up to 60 days old"
    )

    holdings = []
    for _, row in investments.iterrows():
        ticker = str(row.get(ticker_col, "")).strip()
        if not ticker or ticker.lower() in ("nan", "none", ""):
            continue
        try:
            weight = float(str(row[weight_col]).replace(",", "").replace("%", "").strip())
        except (ValueError, TypeError):
            weight = 0.0
        holdings.append(Holding(
            ticker=ticker,
            name=str(row.get(name_col, "")).strip() if name_col else "",
            weight=weight,
            exchange_raw="",
        ))

    if not holdings:
        raise FetcherValidationError(f"EDGAR {etf}: 0 valid holdings parsed")

    return holdings
