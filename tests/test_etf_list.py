import pytest
import responses

from etf_list import _URL, ETFList, ETFListError

LIST = """Nasdaq Traded|Symbol|Security Name|ETF
Y|SPY|State Street SPDR S&P 500 ETF Trust|Y
Y|IWM|iShares Russell 2000 Index Fund|Y
Y|VXX|iPath Series B S&P 500 VIX Short-Term Futures ETN|N
Y|VBF|Invesco Bond Fund Common Stock|N
Y|BKT|BlackRock Income Trust Inc. (The)|N
Y|UHT|Universal Health Realty Income Trust Common Stock|N
Y|COIN|Coinbase Global, Inc. - Class A Common Stock|N
Y|CONL|GraniteShares 2x Long COIN Daily ETF|Y
Y|BRKU|Direxion Daily BRKB Bull 2X ETF|Y
Y|SOXL|Direxion Daily Semiconductor Bull 3X ETF|Y
Y|BRK.B|Berkshire Hathaway Inc. New Common Stock|N
"""


@responses.activate
def test_tells_etfs_from_stocks():
    responses.add(responses.GET, _URL, body=LIST + "File Creation Time: 1228202615:42|||")
    etfs = ETFList()
    assert [etfs.is_etf(t) for t in ("SPY", "IWM", "VXX", "BRK/B", "GONE")] == [
        True, True, True, False, None
    ]
    assert len(responses.calls) == 1


@responses.activate
def test_closed_end_funds_and_single_stock_etfs():
    responses.add(responses.GET, _URL, body=LIST + "File Creation Time: 1228202615:42|||")
    etfs = ETFList()
    assert [etfs.is_etf(t) for t in ("VBF", "BKT", "UHT")] == [True, True, False]
    assert [t for t in ("CONL", "BRKU", "SOXL", "SPY", "COIN", "GONE") if etfs.is_single_stock_etf(t)] == [
        "CONL", "BRKU"
    ]


@responses.activate
@pytest.mark.parametrize("body", [LIST, "<html></html>", ""])
def test_incomplete_list_is_refused(body):
    responses.add(responses.GET, _URL, body=body)
    with pytest.raises(ETFListError):
        ETFList().is_etf("SPY")
