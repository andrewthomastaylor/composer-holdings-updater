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


def test_rebuild_replaces_filter_children():
    tree = copy.deepcopy(FIXTURE)
    diff = rebuild_block(tree, "test-group-abc123", "TEST BLOCK", TICKERS)
    # Navigate to filter node
    filter_node = tree["children"][0]["children"][0]["children"][0]["children"][0]
    assert filter_node["step"] == "filter"
    child_tickers = [c["ticker"] for c in filter_node["children"]]
    assert child_tickers == ["NVDA", "AAPL", "GOOGL"]


def test_rebuild_preserves_existing_uuid():
    tree = copy.deepcopy(FIXTURE)
    rebuild_block(tree, "test-group-abc123", "TEST BLOCK", TICKERS)
    filter_node = tree["children"][0]["children"][0]["children"][0]["children"][0]
    aapl_node = next(c for c in filter_node["children"] if c["ticker"] == "AAPL")
    # AAPL was already in the fixture with this UUID — must be preserved
    assert aapl_node["id"] == "existing-uuid-aapl"


def test_rebuild_generates_new_uuid_for_new_ticker():
    tree = copy.deepcopy(FIXTURE)
    rebuild_block(tree, "test-group-abc123", "TEST BLOCK", TICKERS)
    filter_node = tree["children"][0]["children"][0]["children"][0]["children"][0]
    nvda_node = next(c for c in filter_node["children"] if c["ticker"] == "NVDA")
    # NVDA was not in the original fixture — should get a new UUID
    assert nvda_node["id"] != ""
    assert len(nvda_node["id"]) == 36  # UUID4 format


def test_rebuild_returns_correct_diff():
    tree = copy.deepcopy(FIXTURE)
    diff = rebuild_block(tree, "test-group-abc123", "TEST BLOCK", TICKERS)
    assert isinstance(diff, BlockDiff)
    assert "NVDA" in diff.added
    assert "GOOGL" in diff.added
    assert "MSFT" in diff.removed  # was in fixture, not in new tickers
    assert diff.unchanged == 1     # AAPL was in both old and new


def test_rebuild_raises_when_block_id_not_found():
    tree = copy.deepcopy(FIXTURE)
    with pytest.raises(SymphonyWalkerError, match="not found"):
        rebuild_block(tree, "nonexistent-uuid", "TEST BLOCK", TICKERS)


def test_rebuild_raises_when_no_filter_found():
    tree = copy.deepcopy(FIXTURE)
    # Remove the filter node from the fixture
    tree["children"][0]["children"][0]["children"][0]["children"] = []
    with pytest.raises(SymphonyWalkerError, match="filter"):
        rebuild_block(tree, "test-group-abc123", "TEST BLOCK", TICKERS)


def test_asset_nodes_have_required_fields():
    tree = copy.deepcopy(FIXTURE)
    rebuild_block(tree, "test-group-abc123", "TEST BLOCK", TICKERS)
    filter_node = tree["children"][0]["children"][0]["children"][0]["children"][0]
    for child in filter_node["children"]:
        assert "id" in child
        assert "step" in child
        assert child["step"] == "asset"
        assert "ticker" in child
        assert "exchange" in child
        assert "name" in child
