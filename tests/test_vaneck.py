import io

import pandas as pd
import pytest
import responses

from fetchers import FetcherValidationError
from fetchers.vaneck import _BASE, fetch


def _xlsx():
    rows = [
        ["Daily Holdings (%)", "12/24/2026", None, None, None],
        ["Number", "Ticker", "Holding Name", "Asset Class", "% of Net Assets"],
        ["1", "AVGO", "Broadcom Inc", "Stock", "2.98%"],
        ["2", "2330 TT", "Taiwan Semiconductor", "Stock", "1.50%"],
        ["3", "-USD CASH-", None, "Cash Bal", "0.10%"],
        ["4", "--", "Other/Cash", "Cash", "0.06%"],
    ]
    out = io.BytesIO()
    pd.DataFrame(rows).to_excel(out, index=False, header=False)
    return out.getvalue()


def _page(slug):
    responses.add(responses.GET, f"{_BASE}/moat/", status=302,
                  headers={"Location": f"{_BASE}/{slug}/?redirectVE=generic"})
    responses.add(responses.GET, f"{_BASE}/{slug}/", body="ok")


@responses.activate
def test_reads_stocks_and_skips_cash():
    _page("wide-moat-etf-moat")
    responses.add(responses.GET, f"{_BASE}/wide-moat-etf-moat/downloads/holdings/", body=_xlsx())
    holdings = fetch("MOAT")
    assert [(h.ticker, h.weight) for h in holdings] == [("AVGO", 2.98), ("2330 TT", 1.5)]
    assert holdings[0].exchange_raw == "" and "TT" in holdings[1].exchange_raw


@responses.activate
def test_refuses_a_page_for_another_fund():
    _page("semiconductor-etf-smh")
    with pytest.raises(FetcherValidationError, match="no fund page"):
        fetch("MOAT")
