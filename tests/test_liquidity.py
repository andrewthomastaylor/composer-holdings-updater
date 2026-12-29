import pytest
import responses

from liquidity import _URL, Liquidity, LiquidityError


@responses.activate
def test_averages_daily_dollar_volume():
    responses.add(responses.GET, _URL, json={"next_page_token": None, "bars": {
        "GOOG": [{"v": 10, "c": 2.0}, {"v": 30, "c": 2.0}], "GOOGL": [{"v": 100, "c": 2.0}],
    }})
    assert Liquidity("k", "s").dollar_volume(["GOOGL", "GOOG"]) == {"GOOGL": 200.0, "GOOG": 40.0}


@responses.activate
@pytest.mark.parametrize("response", [
    {"status": 403},
    {"json": {"bars": {"GOOG": [{"v": 1, "c": 1}]}, "next_page_token": None}},
    {"json": {"bars": {}, "next_page_token": "more"}},
])
def test_unknown_volume_is_an_error(response):
    responses.add(responses.GET, _URL, **response)
    with pytest.raises(LiquidityError):
        Liquidity("k", "s").dollar_volume(["GOOGL", "GOOG"])


@responses.activate
def test_too_new():
    bar = {"v": 1, "c": 1}
    responses.add(responses.GET, _URL, json={"bars": {"OLD": [bar] * 3, "NEW": [bar]}})
    assert Liquidity("k", "s").too_new(["OLD", "NEW", "NONE"], 3) == ["NEW", "NONE"]
