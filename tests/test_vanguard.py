import io
import pytest
import responses
import requests
from fetchers import Holding, FetcherValidationError
from fetchers.vanguard import fetch

SAMPLE_CSV = """Vanguard Total Stock Market ETF
Ticker,Security Description,Shares,Market Value,% of Net Assets
AAPL,Apple Inc,1000000,200000000,7.50
MSFT,Microsoft Corp,800000,288000000,6.80
GOOGL,Alphabet Inc,200000,120000000,4.50
"""


@responses.activate
def test_fetch_vti_returns_holdings():
    responses.add(
        responses.GET,
        "https://advisors.vanguard.com/web/ecs/docs/list-view",
        body=SAMPLE_CSV,
        status=200,
        match_querystring=False,
    )
    result = fetch("VTI")
    assert len(result) == 3
    assert all(isinstance(h, Holding) for h in result)
    tickers = [h.ticker for h in result]
    assert "AAPL" in tickers


@responses.activate
def test_fetch_raises_on_missing_ticker_column():
    bad_csv = "col1,col2,col3\nfoo,bar,baz\n"
    responses.add(
        responses.GET,
        "https://advisors.vanguard.com/web/ecs/docs/list-view",
        body=bad_csv,
        status=200,
        match_querystring=False,
    )
    with pytest.raises(FetcherValidationError, match="Ticker"):
        fetch("VTI")


@responses.activate
def test_fetch_raises_on_http_error():
    responses.add(
        responses.GET,
        "https://advisors.vanguard.com/web/ecs/docs/list-view",
        status=500,
        match_querystring=False,
    )
    with pytest.raises(requests.HTTPError):
        fetch("VTI")
