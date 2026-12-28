"""Global X, ProShares and SEC EDGAR, using the layouts those sites publish."""
from datetime import date
from types import SimpleNamespace
from unittest.mock import patch

import pandas as pd
import pytest
import responses

from fetchers import FetcherValidationError, edgar, globalx, proshares


@responses.activate
def test_globalx_skips_title_rows():
    url = f"{globalx._BASE}/botz_full-holdings_{date.today():%Y%m%d}.csv"
    responses.add(responses.GET, url, body=(
        "Global X Robotics ETF\nFund Holdings Data as of 12/24/2026\n"
        "% of Net Assets,Ticker,Name,SEDOL\n"
        "10.31,ISRG,INTUITIVE SURGICAL INC,2871301\n9.33,6954 JP,FANUC CORP,6356934\n"
    ))
    assert [(h.ticker, h.weight) for h in globalx.fetch("BOTZ")] == [("ISRG", 10.31), ("6954 JP", 9.33)]


@responses.activate
def test_proshares_reads_rows_with_trailing_comma():
    responses.add(responses.GET, proshares._BULK_URL, body=(
        "PORTFOLIO HOLDINGS INFORMATION,,,,\nAS OF 12/24/2026,,,,\n,,,,\n"
        "Fund Ticker, Fund Name, Security Ticker, Security Sedol, Security Description, Coupon, "
        "Maturity Date, Shares/Contracts, Exposure Value (Notional + G/L), Market Value\n"
        '"NOBL","Aristocrats","PNR",,"PENTAIR PLC",,,10,,300,\n'
        '"NOBL","Aristocrats","CLX",,"CLOROX COMPANY",,,10,,100,\n'
        '"NOBL","Aristocrats","IQMM",,"PROSHARES GENIUS MNY MKT ETF",,,10,,100,\n'
        '"NOBL","Aristocrats","","","S&P SWAP",,,10,500,,\n'
        '"TQQQ","UltraPro","AAPL",,"APPLE INC",,,10,,999,\n'
    ))
    result = proshares.fetch("NOBL")
    assert [(h.ticker, h.name, h.weight) for h in result] == [
        ("PNR", "PENTAIR PLC", 60.0), ("CLX", "CLOROX COMPANY", 20.0)
    ]


ATOM = """<feed xmlns="http://www.w3.org/2005/Atom">
<company-info><cik>0001454889</cik><conformed-name>SCHWAB STRATEGIC TRUST</conformed-name></company-info>
<entry><content><accession-number>0001-26-1</accession-number><filing-date>2026-10-27</filing-date>
<filing-type>NPORT-P</filing-type></content></entry></feed>"""


def _fetch_edgar(report_series_id):
    report = SimpleNamespace(
        general_info=SimpleNamespace(series_id=report_series_id, rep_period_date="2026-09-30"),
        investment_data=lambda include_derivatives: pd.DataFrame([
            {"ticker": "KO", "name": "Coca-Cola", "pct_value": 4.1, "asset_category": "EC", "investment_country": "US"},
            {"ticker": None, "name": "No Ticker Co", "pct_value": 1.0, "asset_category": "EC", "investment_country": "US"},
            {"ticker": "BOND", "name": "A Bond", "pct_value": 9.0, "asset_category": "DBT", "investment_country": "US"},
        ]),
    )
    responses.add(responses.GET, edgar._BROWSE_URL, body=ATOM)
    fund = SimpleNamespace(series=SimpleNamespace(series_id="S000034163"))
    with patch.dict("os.environ", {"EDGAR_IDENTITY": "Test test@example.com"}), \
         patch("edgar.set_identity"), \
         patch("edgar.funds.Fund", return_value=fund), \
         patch("edgar.Filing", return_value=SimpleNamespace(obj=lambda: report)):
        return edgar.fetch("SCHD")


@responses.activate
def test_edgar_requests_the_funds_own_series_and_keeps_only_stocks():
    assert [h.ticker for h in _fetch_edgar("S000034163")] == ["KO"]
    assert "CIK=S000034163" in responses.calls[0].request.url


@responses.activate
def test_edgar_refuses_another_funds_filing():
    with pytest.raises(FetcherValidationError, match="expected S000034163"):
        _fetch_edgar("S000077692")
