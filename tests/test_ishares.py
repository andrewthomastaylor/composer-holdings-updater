import io
import pytest
import responses
import requests
from fetchers import Holding, FetcherValidationError
from fetchers.ishares import fetch, ISHARES_PRODUCT_IDS

SAMPLE_CSV = """Fund Holdings as of,"2026-05-30"
Shares Held as of,"2026-05-30"

Name,Ticker,Asset Class,Market Value,Weight (%),Notional Value,Nominal Shares Held,ISIN,SEDOL,Price,Location,Exchange,Currency,FX Rate,Market Currency,Accrual Date
Apple Inc,AAPL,Equity,1000000,7.50,1000000,5000,US0378331005,2046251,200.00,United States,NASDAQ,USD,1.0,USD,
Microsoft Corp,MSFT,Equity,900000,6.75,900000,2500,US5949181045,2588173,360.00,United States,NASDAQ,USD,1.0,USD,
Cash,,-,50000,0.38,,,,,1.0,United States,-,USD,1.0,USD,
"""


@responses.activate
def test_fetch_iwm_returns_holdings():
    product_id = ISHARES_PRODUCT_IDS["IWM"]
    responses.add(
        responses.GET,
        f"https://www.ishares.com/us/products/{product_id}/IWM/1467271812596.ajax",
        body=SAMPLE_CSV,
        status=200,
    )
    result = fetch("IWM")
    assert len(result) == 2
    assert all(isinstance(h, Holding) for h in result)
    tickers = [h.ticker for h in result]
    assert "AAPL" in tickers
    assert "MSFT" in tickers


@responses.activate
def test_fetch_filters_cash_rows():
    product_id = ISHARES_PRODUCT_IDS["IWM"]
    responses.add(
        responses.GET,
        f"https://www.ishares.com/us/products/{product_id}/IWM/1467271812596.ajax",
        body=SAMPLE_CSV,
        status=200,
    )
    result = fetch("IWM")
    tickers = [h.ticker for h in result]
    assert "-" not in tickers
    assert "" not in tickers


@responses.activate
def test_fetch_raises_on_zero_rows():
    product_id = ISHARES_PRODUCT_IDS["IWM"]
    empty_csv = "Name,Ticker,Asset Class,Market Value,Weight (%),Exchange\n"
    responses.add(
        responses.GET,
        f"https://www.ishares.com/us/products/{product_id}/IWM/1467271812596.ajax",
        body=empty_csv,
        status=200,
    )
    with pytest.raises(FetcherValidationError):
        fetch("IWM")


@responses.activate
def test_fetch_raises_on_http_error():
    product_id = ISHARES_PRODUCT_IDS["IWM"]
    responses.add(
        responses.GET,
        f"https://www.ishares.com/us/products/{product_id}/IWM/1467271812596.ajax",
        status=404,
    )
    with pytest.raises(requests.HTTPError):
        fetch("IWM")


@responses.activate
def test_fetch_raises_for_unknown_etf():
    # Discovery request returns empty list — no product ID found
    responses.add(
        responses.GET,
        "https://www.ishares.com/us/util/qfs",
        json=[],
        status=200,
    )
    with pytest.raises(FetcherValidationError, match="Could not find iShares product ID"):
        fetch("UNKNOWN_ETF")
