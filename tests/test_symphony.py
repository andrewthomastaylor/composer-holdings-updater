import copy
import json
import pytest
from pathlib import Path
from resolver import ResolvedTicker
from symphony import rebuild_block, BlockDiff, SymphonyWalkerError

FIXTURE = json.loads(
    (Path(__file__).parent / "fixtures" / "symphony_fragment.json").read_text()
)

TICKERS = [
    ResolvedTicker("NVDA", "NVIDIA Corp", "NASDAQ", "SPY", False),
    ResolvedTicker("AAPL", "Apple Inc", "NASDAQ", "SPY", False),
    ResolvedTicker("GOOGL", "Alphabet Inc", "NASDAQ", "SPY", False),
]


def _is_etf(ticker):
    return {"SPY": True, "GONE": None}.get(ticker, False)


def test_rebuild_replaces_filter_children():
    tree = copy.deepcopy(FIXTURE)
    diff = rebuild_block(tree, "test-group-abc123", "TEST BLOCK", TICKERS, _is_etf)
    # Navigate to filter node
    filter_node = tree["children"][0]["children"][0]["children"][0]["children"][0]
    assert filter_node["step"] == "filter"
    child_tickers = [c["ticker"] for c in filter_node["children"]]
    assert child_tickers == ["NVDA", "AAPL", "GOOGL"]


def test_rebuild_preserves_existing_uuid():
    tree = copy.deepcopy(FIXTURE)
    rebuild_block(tree, "test-group-abc123", "TEST BLOCK", TICKERS, _is_etf)
    filter_node = tree["children"][0]["children"][0]["children"][0]["children"][0]
    aapl_node = next(c for c in filter_node["children"] if c["ticker"] == "AAPL")
    # AAPL was already in the fixture with this UUID — must be preserved
    assert aapl_node["id"] == "existing-uuid-aapl"


def test_rebuild_generates_new_uuid_for_new_ticker():
    tree = copy.deepcopy(FIXTURE)
    rebuild_block(tree, "test-group-abc123", "TEST BLOCK", TICKERS, _is_etf)
    filter_node = tree["children"][0]["children"][0]["children"][0]["children"][0]
    nvda_node = next(c for c in filter_node["children"] if c["ticker"] == "NVDA")
    # NVDA was not in the original fixture — should get a new UUID
    assert nvda_node["id"] != ""
    assert len(nvda_node["id"]) == 36  # UUID4 format


def test_rebuild_returns_correct_diff():
    tree = copy.deepcopy(FIXTURE)
    diff = rebuild_block(tree, "test-group-abc123", "TEST BLOCK", TICKERS, _is_etf)
    assert isinstance(diff, BlockDiff)
    assert "NVDA" in diff.added
    assert "GOOGL" in diff.added
    assert "MSFT" in diff.removed  # was in fixture, not in new tickers
    assert diff.unchanged == 1     # AAPL was in both old and new


def test_rebuild_raises_when_block_id_not_found():
    tree = copy.deepcopy(FIXTURE)
    with pytest.raises(SymphonyWalkerError, match="not found"):
        rebuild_block(tree, "nonexistent-uuid", "TEST BLOCK", TICKERS, _is_etf)


def test_rebuild_raises_when_no_filter_found():
    tree = copy.deepcopy(FIXTURE)
    # Remove the filter node from the fixture
    tree["children"][0]["children"][0]["children"][0]["children"] = []
    with pytest.raises(SymphonyWalkerError, match="filter"):
        rebuild_block(tree, "test-group-abc123", "TEST BLOCK", TICKERS, _is_etf)


def test_asset_nodes_have_required_fields():
    tree = copy.deepcopy(FIXTURE)
    rebuild_block(tree, "test-group-abc123", "TEST BLOCK", TICKERS, _is_etf)
    filter_node = tree["children"][0]["children"][0]["children"][0]["children"][0]
    for child in filter_node["children"]:
        assert "id" in child
        assert "step" in child
        assert child["step"] == "asset"
        assert "ticker" in child
        assert "exchange" in child
        assert "name" in child


def _filter(tree):
    return tree["children"][0]["children"][0]["children"][0]["children"][0]


def test_existing_nodes_are_kept_unchanged():
    tree = copy.deepcopy(FIXTURE)
    _filter(tree)["children"][0]["has_marketcap"] = True
    before = copy.deepcopy(_filter(tree)["children"][0])
    rebuild_block(tree, "test-group-abc123", "TEST BLOCK", TICKERS, _is_etf)
    assert before in _filter(tree)["children"]


def test_new_nodes_use_composer_ticker_and_exchange_format():
    tree = copy.deepcopy(FIXTURE)
    berkshire = ResolvedTicker("BRK.B", "Berkshire Hathaway", "NYSE", "SPY", False)
    rebuild_block(tree, "test-group-abc123", "TEST BLOCK", [berkshire], _is_etf)
    node = _filter(tree)["children"][0]
    assert (node["ticker"], node["exchange"]) == ("BRK/B", "XNYS")
    # A second run must recognise it, not report BRK/B removed and BRK.B added
    diff = rebuild_block(tree, "test-group-abc123", "TEST BLOCK", [berkshire], _is_etf)
    assert (diff.added, diff.removed, diff.unchanged) == ([], [], 1)


def test_refuses_to_overwrite_nested_logic():
    tree = copy.deepcopy(FIXTURE)
    _filter(tree)["children"].append({"id": "g", "step": "group", "children": []})
    before = copy.deepcopy(tree)
    with pytest.raises(SymphonyWalkerError, match="non-stock"):
        rebuild_block(tree, "test-group-abc123", "TEST BLOCK", TICKERS, _is_etf)
    assert tree == before


def _add(tree, ticker):
    node = {"id": f"id-{ticker}", "step": "asset", "ticker": ticker, "name": ticker}
    _filter(tree)["children"].append(node)
    return node


def test_etfs_and_unidentified_tickers_are_left_alone():
    tree = copy.deepcopy(FIXTURE)
    kept = [_add(tree, "SPY"), _add(tree, "GONE")]
    diff = rebuild_block(tree, "test-group-abc123", "TEST BLOCK", TICKERS, _is_etf)
    assert all(node in _filter(tree)["children"] for node in kept)
    assert diff.left_alone == ["GONE", "SPY"]
    assert (diff.removed, diff.unchanged) == (["MSFT"], 1)
    assert len(_filter(tree)["children"]) == len(TICKERS) + 2


def test_block_with_only_etfs_is_refused():
    tree = copy.deepcopy(FIXTURE)
    _filter(tree)["children"] = []
    _add(tree, "SPY")
    before = copy.deepcopy(tree)
    with pytest.raises(SymphonyWalkerError, match="no individual stocks"):
        rebuild_block(tree, "test-group-abc123", "TEST BLOCK", TICKERS, _is_etf)
    assert tree == before
