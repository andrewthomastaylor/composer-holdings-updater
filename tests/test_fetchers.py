import pytest
from fetchers import Holding, FetcherValidationError, get_fetcher, PROVIDER_MAP


def test_holding_dataclass():
    h = Holding(ticker="AAPL", name="Apple Inc", weight=7.5, exchange_raw="NASDAQ")
    assert h.ticker == "AAPL"
    assert h.weight == 7.5


def test_get_fetcher_ishares():
    fetch = get_fetcher("IWM")
    from fetchers.ishares import fetch as expected
    assert fetch is expected


def test_get_fetcher_ssga():
    fetch = get_fetcher("SPY")
    from fetchers.ssga import fetch as expected
    assert fetch is expected


def test_get_fetcher_vanguard():
    fetch = get_fetcher("VTI")
    from fetchers.vanguard import fetch as expected
    assert fetch is expected


def test_get_fetcher_case_insensitive():
    fetch_upper = get_fetcher("SPY")
    fetch_lower = get_fetcher("spy")
    assert fetch_upper is fetch_lower


def test_get_fetcher_unknown_raises():
    with pytest.raises(ValueError, match="Unknown ETF 'FAKE'"):
        get_fetcher("FAKE")


def test_fetcher_validation_error_is_exception():
    err = FetcherValidationError("no rows")
    assert isinstance(err, Exception)
