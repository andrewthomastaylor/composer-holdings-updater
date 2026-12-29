"""Tells ETFs and other funds from individual stocks using Nasdaq's directory of all US-listed symbols."""
import csv
import re

import requests

_URL = "https://www.nasdaqtrader.com/dynamic/SymDir/nasdaqtraded.txt"
# Nasdaq only flags ETFs, so exchange-traded notes (VXX) and closed-end funds (VBF, BKT)
# are recognised by name. Property trusts are ordinary stocks.
_FUND_NAME = re.compile(
    r"\bETFs?\b|\bETNs?\b|exchange[- ]traded|\bfunds?\b"
    r"|\b(municipals?|income|bond|credit|equity|dividend|opportunit\w+)\b.*\btrust\b",
    re.IGNORECASE,
)
_PROPERTY = re.compile(r"\b(propert(y|ies)|realty|real estate)\b", re.IGNORECASE)

# Single-stock ETFs name the stock's ticker, e.g. "GraniteShares 2x Long COIN Daily ETF"
_STRATEGY_NAME = re.compile(
    r"\b\d(\.\d+)?X\b|\b(daily|long|short|bull|bear|yieldmax|weeklypay)\b|option income|covered call",
    re.IGNORECASE,
)
# Words in fund names that also happen to be stock tickers
_NOT_A_STOCK = {"REX", "ETN", "AI", "MAX", "AB", "FANG", "MSCI", "US", "USA", "ETF"}

# Where the company's name ends and the share description begins
_SHARE_CLASS = re.compile(
    r"\s+-\s+|\bclass\b|\bseries\b|\bcommon\b|\bcapital stock\b|\bordinary\b", re.IGNORECASE
)


class ETFListError(Exception):
    pass


class ETFList:
    def __init__(self):
        self._is_etf: dict[str, bool] | None = None
        self._names: dict[str, str] = {}

    def _load(self, timeout: int = 30) -> dict[str, bool]:
        try:
            response = requests.get(_URL, headers={"User-Agent": "Mozilla/5.0"}, timeout=timeout)
            response.raise_for_status()
        except requests.RequestException as e:
            raise ETFListError(f"Could not download Nasdaq's symbol list: {e}")

        # The last line is a timestamp; without it the download was cut short
        lines = response.content.decode("utf-8", errors="replace").splitlines()
        if len(lines) < 2 or not lines[-1].startswith("File Creation Time"):
            raise ETFListError("Nasdaq's symbol list is incomplete or has changed format")
        rows = list(csv.DictReader(lines[:-1], delimiter="|", quoting=csv.QUOTE_NONE))
        if not rows or not {"Symbol", "ETF", "Security Name"} <= rows[0].keys():
            raise ETFListError("Nasdaq's symbol list has changed format")

        self._names = {r["Symbol"]: r["Security Name"] or "" for r in rows}
        return {
            r["Symbol"]: r["ETF"] == "Y" or self._named_like_fund(self._names[r["Symbol"]])
            for r in rows
        }

    @staticmethod
    def _named_like_fund(name: str) -> bool:
        return bool(_FUND_NAME.search(name)) and not _PROPERTY.search(name)

    def is_etf(self, ticker: str) -> bool | None:
        """True for ETFs, ETNs and closed-end funds, False for stocks, None if the ticker is not listed."""
        if self._is_etf is None:
            self._is_etf = self._load()
        return self._is_etf.get(ticker.upper().replace("/", "."))

    def company(self, ticker: str) -> str:
        """Company name without the share class, so GOOG and GOOGL match."""
        self.is_etf(ticker)  # makes sure the list is loaded
        symbol = ticker.upper().replace("/", ".")
        name = _SHARE_CLASS.split(self._names.get(symbol, ""))[0].strip(" ,-").lower()
        return name or symbol

    def symbols(self) -> list[str]:
        """Every US-listed ticker."""
        self.is_etf("")  # makes sure the list is loaded
        return list(self._names)

    def name(self, ticker: str) -> str:
        """The security's full name, or an empty string if it is not listed."""
        self.is_etf(ticker)
        return self._names.get(ticker.upper().replace("/", "."), "")

    def is_single_stock_etf(self, ticker: str) -> bool:
        """True for an ETF built on one company's stock, such as CONL (2x Coinbase)."""
        if not self.is_etf(ticker):
            return False
        name = self._names.get(ticker.upper().replace("/", "."), "")
        if not _STRATEGY_NAME.search(name):
            return False
        words = set(re.findall(r"\b[A-Z]{2,5}\b", name)) - _NOT_A_STOCK
        return any(
            self._is_etf.get(w) is False or self._is_etf.get(f"{w[:-1]}.{w[-1]}") is False
            for w in words
        )
