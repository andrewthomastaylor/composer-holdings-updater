import io
from datetime import date, timedelta
import requests
import pandas as pd
from fetchers import Holding, FetcherValidationError

_BASE = "https://assets.globalxetfs.com/funds/holdings"
_MAX_DAYS_BACK = 10  # spans long holiday weekends


def _try_fetch(etf: str, dt: date, timeout: int) -> requests.Response | None:
    url = f"{_BASE}/{etf.lower()}_full-holdings_{dt.strftime('%Y%m%d')}.csv"
    try:
        resp = requests.get(url, headers={"User-Agent": "Mozilla/5.0"}, timeout=timeout)
        if resp.status_code == 200:
            return resp
    except Exception:
        pass
    return None


def fetch(etf: str, timeout: int = 30) -> list[Holding]:
    """Fetch holdings for a Global X ETF, from the newest file in the last _MAX_DAYS_BACK days."""
    today = date.today()
    response = None
    for days_back in range(_MAX_DAYS_BACK):
        response = _try_fetch(etf, today - timedelta(days=days_back), timeout)
        if response:
            break

    if not response:
        raise FetcherValidationError(
            f"Global X CSV for {etf}: no holdings file found in the last {_MAX_DAYS_BACK} days. "
            f"Verify '{etf}' is a Global X ETF."
        )

    try:
        # Fund name and as-of date come before the header row
        lines = response.text.splitlines()
        start = next((i for i, l in enumerate(lines[:20]) if "Ticker" in l and "," in l), 0)
        df = pd.read_csv(io.StringIO("\n".join(lines[start:])))
    except Exception as e:
        raise FetcherValidationError(f"Global X CSV for {etf}: parse error — {e}")

    ticker_col = next((c for c in df.columns if c.strip().lower() == "ticker"), None)
    weight_col = next((c for c in df.columns if "%" in c or "net assets" in c.lower()), None)
    name_col = next((c for c in df.columns if "name" in c.lower()), None)

    if not ticker_col or not weight_col:
        raise FetcherValidationError(
            f"Global X CSV for {etf}: missing columns. Found: {list(df.columns)}"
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
        raise FetcherValidationError(f"Global X {etf}: 0 valid holdings after filtering")

    return holdings
