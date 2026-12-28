import pytest
import responses as resp_lib
from fetchers import Holding
from resolver import Resolver, AlpacaAuthError, ResolvedTicker

ALPACA_ASSETS_URL = "https://paper-api.alpaca.markets/v2/assets"

MOCK_ASSETS = [
    {"symbol": "AAPL", "name": "Apple Inc", "exchange": "NASDAQ", "tradable": True, "asset_class": "us_equity"},
    {"symbol": "MSFT", "name": "Microsoft Corp", "exchange": "NASDAQ", "tradable": True, "asset_class": "us_equity"},
    {"symbol": "ASML", "name": "ASML Holding NV", "exchange": "NASDAQ", "tradable": True, "asset_class": "us_equity"},
    {"symbol": "OLD", "name": "Old Corp", "exchange": "NYSE", "tradable": False, "asset_class": "us_equity"},
]


@resp_lib.activate
def test_resolve_us_tickers():
    resp_lib.add(resp_lib.GET, ALPACA_ASSETS_URL, json=MOCK_ASSETS, status=200)
    resolver = Resolver("key", "secret")
    holdings = [
        Holding("AAPL", "Apple Inc", 7.5, "NASDAQ"),
        Holding("MSFT", "Microsoft Corp", 6.8, "NASDAQ"),
    ]
    resolved, skips = resolver.resolve(holdings, "SPY")
    assert len(resolved) == 2
    assert all(isinstance(r, ResolvedTicker) for r in resolved)
    assert skips == []


@resp_lib.activate
def test_resolve_foreign_adr_substitution():
    resp_lib.add(resp_lib.GET, ALPACA_ASSETS_URL, json=MOCK_ASSETS, status=200)
    resolver = Resolver("key", "secret")
    # ASML is Dutch but trades on NASDAQ — foreign exchange_raw triggers substituted=True
    holdings = [Holding("ASML", "ASML Holding NV", 3.0, "Euronext Amsterdam")]
    resolved, skips = resolver.resolve(holdings, "EFA")
    assert len(resolved) == 1
    assert resolved[0].substituted is True
    assert any("substituted" in s for s in skips)


@resp_lib.activate
def test_resolve_skips_non_tradeable():
    resp_lib.add(resp_lib.GET, ALPACA_ASSETS_URL, json=MOCK_ASSETS, status=200)
    resolver = Resolver("key", "secret")
    holdings = [Holding("OLD", "Old Corp", 1.0, "NYSE")]
    resolved, skips = resolver.resolve(holdings, "SPY")
    assert len(resolved) == 0
    assert any("skipped" in s for s in skips)


@resp_lib.activate
def test_resolve_skips_unknown_ticker():
    resp_lib.add(resp_lib.GET, ALPACA_ASSETS_URL, json=MOCK_ASSETS, status=200)
    resolver = Resolver("key", "secret")
    holdings = [Holding("ZZZZ", "Unknown Corp", 0.5, "")]
    resolved, skips = resolver.resolve(holdings, "SPY")
    assert len(resolved) == 0
    assert any("ZZZZ" in s for s in skips)


@resp_lib.activate
def test_cache_is_used_on_second_call():
    resp_lib.add(resp_lib.GET, ALPACA_ASSETS_URL, json=MOCK_ASSETS, status=200)
    resolver = Resolver("key", "secret")
    holdings = [Holding("AAPL", "Apple", 5.0, "NASDAQ")]
    resolver.resolve(holdings, "SPY")
    resolver.resolve(holdings, "QQQ")  # second call — should NOT fire another HTTP request
    assert len(resp_lib.calls) == 1  # only one real HTTP call


@resp_lib.activate
def test_resolve_raises_on_auth_error():
    resp_lib.add(resp_lib.GET, ALPACA_ASSETS_URL, status=401)
    resolver = Resolver("bad_key", "bad_secret")
    with pytest.raises(AlpacaAuthError):
        resolver.resolve([Holding("AAPL", "Apple", 5.0, "NASDAQ")], "SPY")


def _resolve(assets, holdings):
    resolver = Resolver("key", "secret")
    resolver._cache = {a["symbol"]: a for a in assets}
    return resolver.resolve(holdings, "ETF")


@pytest.mark.parametrize("written", ["BRK.B", "BRK B", "BRK/B", "BRK-B", "BRKB"])
def test_share_class_spellings(written):
    assets = [{"symbol": "BRK.B", "name": "Berkshire Hathaway Inc. Class B", "exchange": "NYSE"}]
    resolved, _ = _resolve(assets, [Holding(written, "BERKSHIRE HATHAWAY INC", 1.7, "NYSE")])
    assert [(r.ticker, r.weight) for r in resolved] == [("BRK.B", 1.7)]


@pytest.mark.parametrize("exchange", ["SIX Swiss Exchange", "foreign ISIN CH"])
def test_foreign_ticker_that_is_another_us_company_is_skipped(exchange):
    assets = [{"symbol": "ROP", "name": "Roper Technologies, Inc. Common Stock", "exchange": "NASDAQ"}]
    resolved, skips = _resolve(assets, [Holding("ROP", "ROCHE PS PAR AG", 1.6, exchange)])
    assert resolved == []
    assert "different company" in skips[0]


def test_european_venues_named_like_us_exchanges_are_foreign():
    from resolver import _is_us_exchange
    assert not _is_us_exchange("Nyse Euronext - Euronext Paris")
    assert not _is_us_exchange("Nasdaq Omx Nordic")
    assert _is_us_exchange("Nyse Mkt Llc")
    assert _is_us_exchange("-")


def test_same_security_on_two_lines_is_combined():
    assets = [{"symbol": "RIO", "name": "Rio Tinto Plc", "exchange": "NYSE"}]
    resolved, _ = _resolve(assets, [
        Holding("RIO", "RIO TINTO PLC", 0.5, "London Stock Exchange"),
        Holding("RIO", "RIO TINTO LTD", 0.25, "Asx - All Markets"),
    ])
    assert [(r.ticker, r.weight) for r in resolved] == [("RIO", 0.75)]
