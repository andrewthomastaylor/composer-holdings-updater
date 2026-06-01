import pytest
from unittest.mock import patch, MagicMock
from fetchers import Holding, FetcherValidationError, get_fetcher


def test_holding_dataclass():
    h = Holding(ticker="AAPL", name="Apple Inc", weight=7.5, exchange_raw="NASDAQ")
    assert h.ticker == "AAPL"
    assert h.weight == 7.5


def _mock_yf(fund_family: str):
    mock = MagicMock()
    mock.get_info.return_value = {"fundFamily": fund_family}
    return mock


def test_get_fetcher_ishares():
    with patch("fetchers.detect._cache", {}), \
         patch("yfinance.Ticker", return_value=_mock_yf("iShares")):
        fetch = get_fetcher("IEFA")
        from fetchers.ishares import fetch as expected
        assert fetch is expected


def test_get_fetcher_ssga():
    with patch("fetchers.detect._cache", {}), \
         patch("yfinance.Ticker", return_value=_mock_yf("SPDR State Street Global Advisors")):
        fetch = get_fetcher("XLC")
        from fetchers.ssga import fetch as expected
        assert fetch is expected


def test_get_fetcher_vanguard():
    with patch("fetchers.detect._cache", {}), \
         patch("yfinance.Ticker", return_value=_mock_yf("Vanguard")):
        fetch = get_fetcher("VXF")
        from fetchers.vanguard import fetch as expected
        assert fetch is expected


def test_get_fetcher_uses_cache():
    with patch("fetchers.detect._cache", {"AAPL": "ssga"}):
        fetch = get_fetcher("AAPL")
        from fetchers.ssga import fetch as expected
        assert fetch is expected


def test_get_fetcher_ark():
    with patch("fetchers.detect._cache", {}), \
         patch("yfinance.Ticker", return_value=_mock_yf("ARK Investment Management")):
        fetch = get_fetcher("ARKK")
        from fetchers.ark import fetch as expected
        assert fetch is expected


def test_get_fetcher_proshares():
    with patch("fetchers.detect._cache", {}), \
         patch("yfinance.Ticker", return_value=_mock_yf("ProShares")):
        fetch = get_fetcher("UPRO")
        from fetchers.proshares import fetch as expected
        assert fetch is expected


def test_get_fetcher_globalx():
    with patch("fetchers.detect._cache", {}), \
         patch("yfinance.Ticker", return_value=_mock_yf("Global X")):
        fetch = get_fetcher("CLOU")
        from fetchers.globalx import fetch as expected
        assert fetch is expected


def test_get_fetcher_unknown_falls_back_to_edgar():
    with patch("fetchers.detect._cache", {}), \
         patch("yfinance.Ticker", return_value=_mock_yf(None)):
        fetch = get_fetcher("UNKNOWN")
        from fetchers.edgar import fetch as expected
        assert fetch is expected


def test_fetcher_validation_error_is_exception():
    assert isinstance(FetcherValidationError("x"), Exception)
