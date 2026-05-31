import pytest
from unittest.mock import patch, MagicMock
from fetchers import FetcherValidationError
from fetchers.detect import detect_provider, _cache


def _mock_ticker(fund_family):
    m = MagicMock()
    m.get_info.return_value = {"fundFamily": fund_family}
    return m


def test_detects_ishares():
    with patch("fetchers.detect._cache", {}), \
         patch("yfinance.Ticker", return_value=_mock_ticker("iShares")):
        assert detect_provider("IEFA") == "ishares"


def test_detects_ssga():
    with patch("fetchers.detect._cache", {}), \
         patch("yfinance.Ticker", return_value=_mock_ticker("SPDR State Street Global Advisors")):
        assert detect_provider("MDY") == "ssga"


def test_detects_blackrock_as_ishares():
    with patch("fetchers.detect._cache", {}), \
         patch("yfinance.Ticker", return_value=_mock_ticker("BlackRock")):
        assert detect_provider("BKLN") == "ishares"


def test_detects_vanguard():
    with patch("fetchers.detect._cache", {}), \
         patch("yfinance.Ticker", return_value=_mock_ticker("Vanguard")):
        assert detect_provider("VXF") == "vanguard"


def test_cache_avoids_second_yfinance_call():
    with patch("fetchers.detect._cache", {"SPY": "ssga"}), \
         patch("yfinance.Ticker") as mock_yf:
        result = detect_provider("SPY")
        assert result == "ssga"
        mock_yf.assert_not_called()


def test_unsupported_provider_raises():
    with patch("fetchers.detect._cache", {}), \
         patch("yfinance.Ticker", return_value=_mock_ticker("ARK Investment Management")):
        with pytest.raises(FetcherValidationError, match="not yet supported"):
            detect_provider("ARKK")


def test_unknown_fund_family_raises():
    with patch("fetchers.detect._cache", {}), \
         patch("yfinance.Ticker", return_value=_mock_ticker("Some Unknown Issuer")):
        with pytest.raises(FetcherValidationError):
            detect_provider("FAKE")
