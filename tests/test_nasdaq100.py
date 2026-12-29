import pytest
import responses

from fetchers import FetcherValidationError, get_fetcher, nasdaq100


def _body(count):
    rows = [
        {"symbol": f"T{i}", "companyName": f"Company {i}", "marketCap": f"{i + 1},000"}
        for i in range(count)
    ]
    return {"data": {"data": {"rows": rows}}}


@responses.activate
def test_qqq_uses_nasdaqs_member_list():
    responses.add(responses.GET, nasdaq100._URL, json=_body(100))
    holdings = get_fetcher("QQQ")("QQQ")
    assert max(holdings, key=lambda h: h.weight).ticker == "T99"
    assert sum(h.weight for h in holdings) == pytest.approx(100)


@responses.activate
@pytest.mark.parametrize("body", [_body(40), {"data": None}])
def test_incomplete_list_is_refused(body, monkeypatch):
    monkeypatch.setattr(nasdaq100.fetch.retry, "sleep", lambda _: None)
    responses.add(responses.GET, nasdaq100._URL, json=body)
    with pytest.raises(FetcherValidationError):
        nasdaq100.fetch("QQQ")


@responses.activate
def test_an_empty_reply_is_tried_again(monkeypatch):
    monkeypatch.setattr(nasdaq100.fetch.retry, "sleep", lambda _: None)
    responses.add(responses.GET, nasdaq100._URL, json={"data": None})
    responses.add(responses.GET, nasdaq100._URL, json=_body(100))
    assert len(nasdaq100.fetch("QQQ")) == 100
