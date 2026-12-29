import io
import re
from urllib.parse import urlparse

import pandas as pd
import requests

from fetchers import FetcherValidationError, Holding

_BASE = "https://www.vaneck.com/us/en/investments"


def fetch(etf: str, timeout: int = 30) -> list[Holding]:
    """Fetch stock holdings for a VanEck ETF via its daily XLSX."""
    etf = etf.lower()
    # The site only serves visitors that keep cookies
    session = requests.Session()
    session.headers["User-Agent"] = "Mozilla/5.0"

    # The ticker alone redirects to the fund's full page name, which the download needs
    page = session.get(f"{_BASE}/{etf}/", timeout=timeout)
    page.raise_for_status()
    slug = urlparse(page.url).path.rstrip("/").split("/")[-1]
    if not slug.endswith(f"-{etf}"):
        raise FetcherValidationError(f"VanEck: no fund page found for '{etf.upper()}'")

    response = session.get(f"{_BASE}/{slug}/downloads/holdings/", timeout=timeout)
    response.raise_for_status()
    try:
        raw = pd.read_excel(io.BytesIO(response.content), header=None, engine="openpyxl", dtype=str)
    except Exception as e:
        raise FetcherValidationError(f"VanEck XLSX for {etf.upper()}: could not be read — {e}")

    header = next((i for i, row in raw.iterrows() if "Ticker" in row.values), None)
    if header is None:
        raise FetcherValidationError(f"VanEck XLSX for {etf.upper()}: no 'Ticker' column")
    df = raw.iloc[header + 1:]
    df.columns = [str(c).strip() for c in raw.iloc[header]]
    missing = {"Ticker", "Holding Name", "Asset Class", "% of Net Assets"} - set(df.columns)
    if missing:
        raise FetcherValidationError(
            f"VanEck XLSX for {etf.upper()}: missing columns {sorted(missing)}"
        )

    holdings = []
    for _, row in df[df["Asset Class"] == "Stock"].iterrows():
        try:
            weight = float(str(row["% of Net Assets"]).replace(",", "").replace("%", ""))
        except ValueError:
            continue
        ticker = str(row["Ticker"]).strip()
        if not weight > 0 or ticker in ("", "nan", "--"):
            continue
        # Foreign listings carry a two-letter market code, such as "2330 TT"
        market = re.fullmatch(r"\S+ ([A-Z]{2})", ticker)
        foreign = bool(market) and market.group(1) != "US"
        holdings.append(Holding(
            ticker=ticker.removesuffix(" US"),
            name=str(row["Holding Name"]).strip(),
            weight=weight,
            exchange_raw=f"foreign market {market.group(1)}" if foreign else "",
        ))

    if not holdings:
        raise FetcherValidationError(f"VanEck {etf.upper()}: 0 stock holdings found")
    return holdings
