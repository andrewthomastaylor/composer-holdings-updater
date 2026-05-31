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


def test_get_fetcher_unknown_provider_raises():
    with patch("fetchers.detect._cache", {}), \
         patch("yfinance.Ticker", return_value=_mock_yf("ARK Investment Management")):
        with pytest.raises(FetcherValidationError, match="not yet supported"):
            get_fetcher("ARKK")


def test_get_fetcher_no_fund_family_raises():
    with patch("fetchers.detect._cache", {}), \
         patch("yfinance.Ticker", return_value=_mock_yf(None)):
        with pytest.raises(FetcherValidationError):
            get_fetcher("UNKNOWN")


def test_fetcher_validation_error_is_exception():
    assert isinstance(FetcherValidationError("x"), Exception)
