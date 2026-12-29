"""Picks the best leveraged ETF for each company, from the fund names in Nasdaq's symbol list."""
import re

from etf_list import ETFList
from liquidity import Liquidity

MIN_LEVERAGE = 2.0
# These funds are young, so the one-year rule for stocks is not used. This is roughly what
# Composer needs before it can rank over 10 days.
MIN_HISTORY_DAYS = 36

_NAMES = [
    re.compile(r"Direxion Daily (?P<of>\S+) (?P<side>Bull|Bear) (?P<x>[\d.]+)X"),
    re.compile(r"GraniteShares (?P<x>[\d.]+)x (?P<side>Long|Short) (?P<of>\S+) Daily"),
    re.compile(r"T-?R(?:EX|ex) (?P<x>[\d.]+)X (?P<side>Long|Inverse) (?P<of>\S+) Daily Target"),
    re.compile(r"Defiance Daily Target (?P<x>[\d.]+)[Xx] (?P<side>Long|Short) (?P<of>\S+) ETF"),
    re.compile(r"Defiance (?P<x>[\d.]+)X (?P<of>\S+) (?P<side>Long|Short) Daily"),
]
# Used only for companies in the list or covered by an issuer above; it has many others
_EXTRA = re.compile(r"Tradr (?P<x>[\d.]+)X (?P<side>Long|Short) (?P<of>\S+) Daily")

# Fund names that give the company, or an odd spelling, instead of the ticker
_COMPANY = {
    "APPLE": "AAPL", "ALPHABET": "GOOGL", "GOOG": "GOOGL", "MICROSOFT": "MSFT", "NVIDIA": "NVDA",
    "TESLA": "TSLA", "BRKB": "BRK.B", "SPACEX": "SPCX", "ANTHROPIC": "ANT",
}
_NOT_A_COMPANY = {"GOLD"}  # the metal, though it is also a stock ticker


def describe(ticker: str, etfs: ETFList) -> tuple[str, str, float] | None:
    """(stock, "long" or "short", leverage) for a leveraged single-stock ETF, otherwise None."""
    if not etfs.is_etf(ticker):
        return None
    name = etfs.name(ticker).replace("SK Hynix", "SKHY")
    match = next((m for p in (*_NAMES, _EXTRA) if (m := p.search(name))), None)
    if not match or match["of"].upper() in _NOT_A_COMPANY:
        return None
    stock = _COMPANY.get(match["of"].upper(), match["of"])
    if etfs.is_etf(stock) is not False:
        return None  # an index, a sector, crypto or another ETF
    return stock, "long" if match["side"] in ("Bull", "Long") else "short", float(match["x"])


def pick(
    side: str, current: list[str], tradeable: set[str], etfs: ETFList, liquidity: Liquidity
) -> list[str]:
    """
    One fund per company: the highest leverage, then the most actively traded. Companies
    with no fund of at least MIN_LEVERAGE are left out. Most actively traded first.
    """
    covered = {d[0] for t in current if (d := describe(t, etfs))}
    funds: dict[str, tuple[str, str, float]] = {}
    for ticker in etfs.symbols():
        found = describe(ticker, etfs) if ticker in tradeable else None
        if not found or found[1] != side or found[2] < MIN_LEVERAGE:
            continue
        funds[ticker] = found

    # Companies the main issuers cover count too, so a second run gives the same list
    extra = {t for t in funds if _EXTRA.search(etfs.name(t))}
    covered |= {funds[t][0] for t in funds.keys() - extra}
    funds = {t: f for t, f in funds.items() if t not in extra or f[0] in covered}

    for ticker in liquidity.too_new(sorted(funds), MIN_HISTORY_DAYS):
        del funds[ticker]
    volume = liquidity.dollar_volume(list(funds)) if funds else {}

    best: dict[str, str] = {}
    for ticker, (stock, _, leverage) in funds.items():
        rival = best.get(stock)
        if rival is None or (leverage, volume[ticker]) > (funds[rival][2], volume[rival]):
            best[stock] = ticker
    return sorted(best.values(), key=lambda t: volume[t], reverse=True)
