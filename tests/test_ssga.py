import io
import pytest
import responses
import requests
import pandas as pd
from fetchers import Holding, FetcherValidationError
from fetchers.ssga import fetch


def _make_xlsx_bytes(rows: list[dict]) -> bytes:
    """Build a minimal SSGA-style XLSX in memory for testing."""
    df = pd.DataFrame(rows)
    buf = io.BytesIO()
    with pd.ExcelWriter(buf, engine="openpyxl") as writer:
        pd.DataFrame([["SPDR S&P 500 ETF Trust"]]).to_excel(
            writer, index=False, header=False
        )
    from openpyxl import load_workbook
    buf.seek(0)
    wb = load_workbook(buf)
    ws = wb.active
    if rows:
        ws.append(list(df.columns))
        for _, row in df.iterrows():
            ws.append(list(row))
    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()


SAMPLE_ROWS = [
    {"Ticker": "NVDA", "Name": "NVIDIA Corp", "Weight (%)": 6.5},
    {"Ticker": "AAPL", "Name": "Apple Inc", "Weight (%)": 7.2},
    {"Ticker": "MSFT", "Name": "Microsoft Corp", "Weight (%)": 6.1},
]


@responses.activate
def test_fetch_spy_returns_holdings():
    responses.add(
        responses.GET,
        "https://www.ssga.com/us/en/intermediary/etfs/assets/file/us/factsheets/holdings/holdings-daily-us-en-spy.xlsx",
        body=_make_xlsx_bytes(SAMPLE_ROWS),
        status=200,
        content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )
    result = fetch("SPY")
    assert len(result) == 3
    assert all(isinstance(h, Holding) for h in result)


@responses.activate
def test_fetch_uses_lowercase_ticker_in_url():
    responses.add(
        responses.GET,
        "https://www.ssga.com/us/en/intermediary/etfs/assets/file/us/factsheets/holdings/holdings-daily-us-en-xlc.xlsx",
        body=_make_xlsx_bytes(SAMPLE_ROWS),
        status=200,
    )
    result = fetch("XLC")  # uppercase input → lowercase in URL
    assert len(result) == 3


@responses.activate
def test_fetch_raises_on_zero_rows():
    responses.add(
        responses.GET,
        "https://www.ssga.com/us/en/intermediary/etfs/assets/file/us/factsheets/holdings/holdings-daily-us-en-spy.xlsx",
        body=_make_xlsx_bytes([]),
        status=200,
    )
    with pytest.raises(FetcherValidationError):
        fetch("SPY")


@responses.activate
def test_fetch_raises_on_http_error():
    responses.add(
        responses.GET,
        "https://www.ssga.com/us/en/intermediary/etfs/assets/file/us/factsheets/holdings/holdings-daily-us-en-spy.xlsx",
        status=403,
    )
    with pytest.raises(requests.HTTPError):
        fetch("SPY")
