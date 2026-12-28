import logging
import os
import xml.etree.ElementTree as ET

import requests

from fetchers import Holding, FetcherValidationError

logger = logging.getLogger(__name__)

_BROWSE_URL = "https://www.sec.gov/cgi-bin/browse-edgar"
_ATOM = "{http://www.w3.org/2005/Atom}"


def _latest_report(etf: str, identity: str, timeout: int):
    """
    Latest N-PORT report for exactly this ETF.

    One trust files a separate N-PORT for each of its funds, so the trust's newest
    filing usually belongs to a different fund. Look filings up by SEC series ID and
    check the ID on the report itself.
    """
    from edgar import Filing
    from edgar.funds import Fund

    series = Fund(etf).series
    series_id = getattr(series, "series_id", None) or ""
    if not (series_id.startswith("S") and series_id[1:].isdigit()):
        raise FetcherValidationError(f"No SEC fund series found for '{etf}'")

    response = requests.get(
        _BROWSE_URL,
        params={
            "action": "getcompany", "CIK": series_id, "type": "NPORT-P",
            "count": 10, "output": "atom",
        },
        headers={"User-Agent": identity},
        timeout=timeout,
    )
    response.raise_for_status()
    feed = ET.fromstring(response.content)
    cik = feed.findtext(f"{_ATOM}company-info/{_ATOM}cik")
    company = feed.findtext(f"{_ATOM}company-info/{_ATOM}conformed-name") or ""
    entry = feed.find(f"{_ATOM}entry/{_ATOM}content")
    if entry is None or not cik:
        raise FetcherValidationError(f"No N-PORT filings found for '{etf}' on SEC EDGAR")

    report = Filing(
        cik=int(cik),
        company=company,
        form=entry.findtext(f"{_ATOM}filing-type"),
        filing_date=entry.findtext(f"{_ATOM}filing-date"),
        accession_no=entry.findtext(f"{_ATOM}accession-number"),
    ).obj()

    found = report.general_info.series_id
    if found != series_id:
        raise FetcherValidationError(
            f"SEC filing for '{etf}' is for series {found}, expected {series_id}"
        )
    return report


def fetch(etf: str, timeout: int = 30) -> list[Holding]:
    """
    Universal fallback: fetch ETF holdings via SEC EDGAR N-PORT filings.
    Data lag: ~60 days or more. Requires EDGAR_IDENTITY in environment.
    """
    try:
        import edgar
    except ImportError:
        raise FetcherValidationError(
            "edgartools not installed. Run: pip install edgartools"
        )

    identity = os.getenv("EDGAR_IDENTITY")
    if not identity:
        raise FetcherValidationError(
            "EDGAR_IDENTITY not set. Add 'Your Name your@email.com' to .env"
        )

    edgar.set_identity(identity)

    try:
        report = _latest_report(etf, identity, timeout)
        df = report.investment_data(include_derivatives=False)
    except FetcherValidationError:
        raise
    except Exception as e:
        raise FetcherValidationError(f"SEC EDGAR lookup failed for '{etf}': {e}")

    missing_cols = {"ticker", "name", "pct_value", "asset_category"} - set(df.columns)
    if missing_cols:
        raise FetcherValidationError(
            f"EDGAR N-PORT for '{etf}': missing columns {sorted(missing_cols)}"
        )

    logger.warning(
        f"Using SEC EDGAR fallback for '{etf}' — holdings as of "
        f"{getattr(report.general_info, 'rep_period_date', 'unknown date')}"
    )

    holdings = []
    unidentified = []
    for _, row in df[df["asset_category"].isin(["EC", "EP"])].iterrows():
        try:
            weight = float(row["pct_value"])
        except (ValueError, TypeError):
            continue
        if not weight > 0:
            continue
        name = str(row["name"]).strip()
        ticker = str(row["ticker"] or "").strip()
        if not ticker or ticker.lower() in ("nan", "none", "n/a"):
            unidentified.append((weight, name))
            continue
        country = str(row.get("investment_country") or "").strip()
        holdings.append(Holding(
            ticker=ticker,
            name=name,
            weight=weight,
            exchange_raw=f"foreign country {country}" if country not in ("", "US", "nan", "None") else "",
        ))

    if unidentified:
        unidentified.sort(reverse=True)
        logger.warning(
            f"EDGAR {etf}: {len(unidentified)} stocks have no ticker in the filing and were "
            f"left out; largest: {', '.join(f'{n} ({w:.2f}%)' for w, n in unidentified[:3])}"
        )

    if not holdings:
        raise FetcherValidationError(f"EDGAR {etf}: 0 valid stock holdings parsed")

    return holdings
