import pytest
import requests
import responses
from responses.matchers import query_param_matcher
from fetchers import FetcherValidationError
from fetchers.vanguard import fetch

URL = "https://investor.vanguard.com/vmf/api/VTI/portfolio-holding/stock"


def _row(ticker, weight, isin="US0000000000"):
    return {"ticker": ticker, "longName": f"{ticker} Inc.", "percentWeight": weight, "isin": isin}


def _page(start, size, rows):
    responses.add(
        responses.GET, URL, json={"size": size, "fund": {"entity": rows}},
        match=[query_param_matcher({"start": start, "count": 500})],
    )


@responses.activate
def test_fetch_reads_every_page():
    _page(1, 501, [_row("AAPL", "7.30")] + [_row("TINY", "0.00")] * 499)
    _page(501, 501, [_row("ASML", "1.00", isin="NL0010273215")])
    result = fetch("vti")
    assert [(h.ticker, h.weight, h.exchange_raw) for h in result] == [
        ("AAPL", 7.3, ""), ("ASML", 1.0, "foreign ISIN NL")
    ]


@responses.activate
def test_fetch_refuses_partial_list():
    _page(1, 900, [_row("AAPL", "7.30")] * 500)
    _page(501, 900, [])
    with pytest.raises(FetcherValidationError, match="incomplete"):
        fetch("VTI")


@responses.activate
def test_fetch_raises_on_unexpected_format():
    responses.add(responses.GET, URL, body="<html></html>")
    with pytest.raises(FetcherValidationError, match="unexpected response"):
        fetch("VTI")


@responses.activate
def test_fetch_raises_on_http_error():
    responses.add(responses.GET, URL, status=500)
    with pytest.raises(requests.HTTPError):
        fetch("VTI")
