import copy
import json
import pytest
from pathlib import Path
from resolver import ResolvedTicker
from symphony import (
    BlockDiff, SymphonyWalkerError, all_tickers, rebuild_block, remove_ticker, rename_ticker,
)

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


def _fixed(step, *tickers):
    return {"id": "root", "step": "root", "children": [{"id": "g", "step": "group", "children": [
        {"id": "w", "step": step, "children": [
            {"id": f"n{i}", "step": "asset", "ticker": t} for i, t in enumerate(tickers)
        ]}
    ]}]}


def test_fixed_list_is_updated_and_repeats_are_dropped():
    tree = _fixed("wt-cash-equal", "AAPL", "GOOGL", "MSFT", "GOOGL")
    diff = rebuild_block(tree, "g", "G", TICKERS, _is_etf)
    children = tree["children"][0]["children"][0]["children"]
    assert [c["ticker"] for c in children] == ["NVDA", "AAPL", "GOOGL"]
    assert children[2]["id"] == "n1"
    assert diff.added == ["NVDA"]
    assert diff.removed == ["MSFT", "GOOGL (listed twice)"]


def test_fixed_list_with_set_weights_is_refused():
    with pytest.raises(SymphonyWalkerError, match="plain stock list"):
        rebuild_block(_fixed("wt-cash-specified", "AAPL"), "g", "G", TICKERS, _is_etf)


def test_swap_changes_one_stock_once():
    from symphony import swap_ticker
    tree = _fixed("wt-inverse-vol", "MMM", "O")
    itw = ResolvedTicker("ITW", "Illinois Tool Works", "NYSE", "", False)
    diff = swap_ticker(tree, "g", "G", "MMM", itw)
    children = tree["children"][0]["children"][0]["children"]
    assert [c["ticker"] for c in children] == ["ITW", "O"]
    assert (diff.added, diff.removed, diff.unchanged) == (["ITW"], ["MMM"], 1)
    again = swap_ticker(tree, "g", "G", "MMM", itw)
    assert not again.added and not again.removed
    with pytest.raises(SymphonyWalkerError, match="Cannot replace"):
        swap_ticker(tree, "g", "G", "KO", TICKERS[0])


def test_swap_also_changes_the_condition():
    from symphony import swap_ticker
    tree = {"id": "root", "step": "root", "children": [{"id": "g", "step": "group", "children": [
        {"id": "i", "step": "if", "children": [
            {"id": "a", "step": "if-child", "lhs-val": "GOOG", "rhs-val": "GOOG",
             "rhs-window-days": "210", "children": [{"id": "n", "step": "asset", "ticker": "GOOG"}]},
            {"id": "b", "step": "if-child", "is-else-condition?": True, "children": [
                {"id": "s", "step": "asset", "ticker": "SHV"}]},
        ]}]}]}
    swap_ticker(tree, "g", "G", "GOOG", ResolvedTicker("AVGO", "Broadcom", "NASDAQ", "", False))
    buy = tree["children"][0]["children"][0]["children"][0]
    assert (buy["lhs-val"], buy["rhs-val"], buy["rhs-window-days"]) == ("AVGO", "AVGO", "210")
    assert buy["children"][0]["ticker"] == "AVGO"
    assert "GOOG" not in json.dumps(tree)


def test_one_of_two_filters_can_be_chosen_by_its_id():
    def ranked(node_id, ticker):
        return {"id": node_id, "step": "filter", "select-n": "1",
                "children": [{"id": node_id + "x", "step": "asset", "ticker": ticker}]}
    tree = {"id": "root", "step": "root", "children": [
        {"id": "g", "step": "group", "children": [ranked("f1", "MSFT"), ranked("f2", "MSFT")]}]}
    with pytest.raises(SymphonyWalkerError, match="2 filter nodes"):
        rebuild_block(tree, "g", "G", TICKERS, _is_etf)
    rebuild_block(tree, "f1", "G", TICKERS, _is_etf)
    first, second = tree["children"][0]["children"]
    assert [c["ticker"] for c in first["children"]] == ["NVDA", "AAPL", "GOOGL"]
    assert [c["ticker"] for c in second["children"]] == ["MSFT"]


def _asset(ticker):
    return {"step": "asset", "id": f"id-{ticker}", "ticker": ticker, "name": ticker}


def _if(ticker, bought, otherwise):
    condition = {"lhs": {"ticker": ticker}, "comparator": "lt", "rhs": {"constant": 20}}
    return {"step": "if", "id": f"if-{ticker}", "children": [
        {"step": "if-child", "id": f"yes-{ticker}", "is-else-condition?": False,
         "lhs-val": ticker, "rhs-val": "20", "condition": condition, "children": bought},
        {"step": "if-child", "id": f"no-{ticker}", "is-else-condition?": True,
         "children": otherwise},
    ]}


def _tree(*children, step="wt-cash-equal"):
    return {"step": "root", "id": "r", "children": [
        {"step": step, "id": "w", "children": list(children)}
    ]}


GLLD = ResolvedTicker("GLLD", "Gold 3X", "ARCA", "", False)


def test_rename_changes_purchases_and_both_forms_of_condition():
    tree = _tree(_if("SHNY", [_asset("SHNY")], [_asset("BIL")]))
    tree["children"][0]["children"][0]["children"][0]["children"][0]["weight"] = {"num": 7}
    diff = rename_ticker(tree, "SHNY", GLLD)
    assert (diff.added, diff.removed) == (["GLLD"], ["SHNY"])
    assert "SHNY" not in json.dumps({k: v for k, v in tree.items()}).replace("-SHNY", "")
    bought = tree["children"][0]["children"][0]["children"][0]["children"][0]
    assert (bought["id"], bought["weight"], bought["exchange"]) == ("id-SHNY", {"num": 7}, "ARCX")
    assert not rename_ticker(tree, "SHNY", GLLD).added  # safe to run again


def test_rename_is_refused_when_it_would_list_a_ticker_twice():
    with pytest.raises(SymphonyWalkerError, match="same list"):
        rename_ticker(_tree(_asset("SHNY"), _asset("GLLD")), "SHNY", GLLD)


def test_remove_drops_it_from_lists_and_keeps_the_else_of_its_condition():
    tree = _tree(_if("EA", [_asset("EA")], [_asset("NFLX"), _asset("EA")]))
    tree["children"][0]["children"][0]["children"][1]["step"] = "wt-cash-equal"
    assert remove_ticker(tree, "EA").removed == ["EA"]
    assert all_tickers(tree) == ["NFLX"]
    assert not remove_ticker(tree, "EA").removed


def test_remove_drops_the_whole_choice_inside_a_filter():
    tree = _tree(
        _if("EA", [_asset("EA")], [_asset("BIL")]),
        _if("KO", [_asset("KO")], [_asset("BIL")]), step="filter",
    )
    remove_ticker(tree, "EA")
    assert all_tickers(tree) == ["BIL", "KO"]


@pytest.mark.parametrize("tree", [
    _tree(_asset("EA")),                                                      # leaves nothing
    _tree(_asset("EA"), _asset("KO"), step="wt-cash-specified"),              # set weights
    _tree(_if("EA", [{"step": "group", "id": "g", "children": []}], [_asset("KO")])),
    _tree(_if("KO", [_asset("EA")], [_asset("BIL")])),                        # bought by another rule
])
def test_remove_is_refused_when_a_person_must_decide(tree):
    with pytest.raises(SymphonyWalkerError):
        remove_ticker(tree, "EA")
