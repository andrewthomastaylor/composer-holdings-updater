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
