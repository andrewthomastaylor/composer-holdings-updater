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


def test_detects_ark():
    with patch("fetchers.detect._cache", {}), \
         patch("yfinance.Ticker", return_value=_mock_ticker("ARK Investment Management")):
        assert detect_provider("ARKK") == "ark"


def test_detects_proshares():
    with patch("fetchers.detect._cache", {}), \
         patch("yfinance.Ticker", return_value=_mock_ticker("ProShares")):
        assert detect_provider("UPRO") == "proshares"


def test_detects_globalx():
    with patch("fetchers.detect._cache", {}), \
         patch("yfinance.Ticker", return_value=_mock_ticker("Global X")):
        assert detect_provider("CLOU") == "globalx"


def test_unknown_fund_family_falls_back_to_edgar():
    with patch("fetchers.detect._cache", {}), \
         patch("yfinance.Ticker", return_value=_mock_ticker("Some Unknown Issuer")):
        assert detect_provider("FAKE") == "edgar"


def test_yfinance_error_falls_back_to_edgar():
    with patch("fetchers.detect._cache", {}), \
         patch("yfinance.Ticker", side_effect=Exception("network error")):
        assert detect_provider("ANYTHING") == "edgar"


def test_detects_ark_etf_trust():
    with patch("fetchers.detect._cache", {}), \
         patch("yfinance.Ticker", return_value=_mock_ticker("ARK ETF Trust")):
        assert detect_provider("ARKK") == "ark"
