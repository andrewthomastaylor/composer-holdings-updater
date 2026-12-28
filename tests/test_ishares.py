import pytest
import requests
import responses
from fetchers import FetcherValidationError
from fetchers import ishares
from fetchers.ishares import fetch

PAGE = "/us/products/239710/ishares-russell-2000-etf"
CSV_URL = f"https://www.ishares.com{PAGE}/latest-holdings.csv"

HEAD = 'iShares Russell 2000 ETF\nFund Holdings as of,"Dec 24, 2026"\n\n'
SAMPLE_CSV = HEAD + """Ticker,Name,Sector,Asset Class,Market Value,Weight (%),Exchange
"AAPL","APPLE","IT","Equity","1,000","7.50","NASDAQ"
"BRK B","BERKSHIRE HATHAWAY","Fin","Equity","900","6.75","NYSE"
"NA","NANO LABS","IT","Equity","10","0.10","NASDAQ"
"XTSLA","BLK CSH FND","Cash","Money Market","50","0.38","-"
"-","USD CASH","Cash","Cash","50","0.38","-"
"""


@pytest.fixture(autouse=True)
def product_list():
    ishares._product_pages.clear()
    with responses.RequestsMock(assert_all_requests_are_fired=False) as mock:
        mock.add(
            responses.GET, ishares._SCREENER_URL,
            json={"239710": {"localExchangeTicker": "IWM", "productPageUrl": PAGE}},
        )
        yield mock
    ishares._product_pages.clear()


def test_fetch_uses_product_list_and_drops_cash(product_list):
    product_list.add(responses.GET, CSV_URL, body=SAMPLE_CSV)
    assert [(h.ticker, h.weight) for h in fetch("iwm")] == [
        ("AAPL", 7.5), ("BRK B", 6.75), ("NA", 0.1)
    ]


def test_fetch_prefers_market_weight_over_notional(product_list):
    product_list.add(responses.GET, CSV_URL, body=HEAD + (
        "Ticker,Name,Asset Class,Exchange,Notional Weight,Market Weight\n"
        '"AAPL","APPLE","Equity","NASDAQ","7.82","7.83"\n'
    ))
    assert fetch("IWM")[0].weight == 7.83


def test_fetch_raises_on_zero_rows(product_list):
    product_list.add(responses.GET, CSV_URL, body="Ticker,Name,Asset Class,Weight (%),Exchange\n")
    with pytest.raises(FetcherValidationError):
        fetch("IWM")


def test_fetch_raises_when_html_is_returned(product_list):
    product_list.add(responses.GET, CSV_URL, body="<!DOCTYPE html><html></html>")
    with pytest.raises(FetcherValidationError, match="header row"):
        fetch("IWM")


def test_fetch_raises_on_http_error(product_list):
    product_list.add(responses.GET, CSV_URL, status=404)
    with pytest.raises(requests.HTTPError):
        fetch("IWM")


def test_fetch_raises_for_unknown_etf():
    with pytest.raises(FetcherValidationError, match="Could not find iShares product ID"):
        fetch("UNKNOWN_ETF")
