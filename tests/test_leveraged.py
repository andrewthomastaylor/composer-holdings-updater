import pytest

from etf_list import ETFList
from leveraged import describe, pick

FUNDS = {
    "PLTD": "Direxion Daily PLTR Bear 1X ETF",
    "PLTZ": "Defiance Daily Target 2x Short PLTR ETF",
    "AAPD": "Direxion Daily AAPL Bear 1X ETF",
    "NVDX": "T-Rex 2X Long NVIDIA Daily Target ETF",
    "NVDL": "GraniteShares 2x Long NVDA Daily ETF",
    "NEWL": "GraniteShares 2x Long AAPL Daily ETF",
    "TRAD": "Tradr 2X Short AAPL Daily ETF",
    "UGLD": "Direxion Daily Gold Bull 2X ETF",
    "BTCL": "T-Rex 2X Long Bitcoin Daily Target ETF",
}
VOLUME = {"PLTD": 130, "PLTZ": 16, "NVDX": 5, "NVDL": 50, "TRAD": 1}


class Trading:
    def too_new(self, tickers, days):
        return [t for t in tickers if t == "NEWL"]

    def dollar_volume(self, tickers):
        return {t: VOLUME[t] for t in tickers}


@pytest.fixture
def etfs():
    e = ETFList()
    stocks = ("PLTR", "AAPL", "NVDA", "GOLD")
    e._is_etf = {t: True for t in FUNDS} | {t: False for t in stocks}
    e._names = FUNDS | {t: f"{t} Inc." for t in stocks}
    return e


def test_describe_reads_the_company_side_and_leverage(etfs):
    assert describe("NVDX", etfs) == ("NVDA", "long", 2.0)
    assert describe("PLTD", etfs) == ("PLTR", "short", 1.0)
    assert [describe(t, etfs) for t in ("UGLD", "BTCL", "PLTR", "GONE")] == [None] * 4


def test_leverage_comes_before_volume_and_1x_funds_are_left_out(etfs):
    assert pick("short", ["PLTD"], set(FUNDS), etfs, Trading()) == ["PLTZ"]


def test_extra_issuer_is_used_only_for_companies_already_listed(etfs):
    assert pick("short", ["PLTD", "AAPD"], set(FUNDS), etfs, Trading()) == ["PLTZ", "TRAD"]


def test_volume_breaks_ties_and_funds_that_are_too_new_wait(etfs):
    assert pick("long", [], set(FUNDS), etfs, Trading()) == ["NVDL"]


def test_a_second_run_gives_the_same_list(etfs):
    etfs._names = etfs._names | {"TRPL": "Tradr 2X Short PLTR Daily ETF"}
    etfs._is_etf["TRPL"] = True
    trading = Trading()
    trading.dollar_volume = lambda tickers: {t: {"TRPL": 99}.get(t, 1) for t in tickers}
    first = pick("short", [], set(etfs._names), etfs, trading)
    assert first == ["TRPL"] == pick("short", first, set(etfs._names), etfs, trading)
