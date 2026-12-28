import uuid
import logging
from collections.abc import Callable
from dataclasses import dataclass, field

from resolver import ResolvedTicker

logger = logging.getLogger(__name__)


class SymphonyWalkerError(Exception):
    pass


@dataclass
class BlockDiff:
    block_id: str
    group_name: str
    added: list[str] = field(default_factory=list)
    removed: list[str] = field(default_factory=list)
    unchanged: int = 0
    left_alone: list[str] = field(default_factory=list)  # ETFs and unidentified tickers


def _collect_groups(node: dict, block_id: str, results: list) -> None:
    """Recursively collect all group nodes matching block_id."""
    if node.get("id") == block_id and node.get("step") == "group":
        results.append(node)
    for child in node.get("children", []):
        _collect_groups(child, block_id, results)


def _collect_filters(node: dict, results: list) -> None:
    """Recursively collect all filter nodes under the given node."""
    if node.get("step") == "filter":
        results.append(node)
    for child in node.get("children", []):
        _collect_filters(child, results)


# Alpaca exchange name → the MIC code Composer uses
_EXCHANGE_MIC = {
    "NASDAQ": "XNAS",
    "NYSE": "XNYS",
    "AMEX": "XASE",
    "ARCA": "ARCX",
    "BATS": "BATS",
}


def _composer_ticker(ticker: str) -> str:
    """Composer writes share classes with a slash (BRK/B); Alpaca uses a dot (BRK.B)."""
    return ticker.upper().replace(".", "/")


def _make_asset_node(ticker: ResolvedTicker) -> dict:
    node = {
        "id": str(uuid.uuid4()),
        "step": "asset",
        "ticker": _composer_ticker(ticker.ticker),
        "name": ticker.name,
    }
    # exchange is optional in Composer's schema, so omit it when the code is unknown
    if ticker.exchange in _EXCHANGE_MIC:
        node["exchange"] = _EXCHANGE_MIC[ticker.exchange]
    return node


def _find_filter(symphony_json: dict, block_id: str, group_name: str) -> dict:
    """Return the single filter node under the group block_id, or raise SymphonyWalkerError."""
    groups = []
    _collect_groups(symphony_json, block_id, groups)

    if len(groups) == 0:
        raise SymphonyWalkerError(
            f"block_id '{block_id}' ('{group_name}') not found in symphony tree"
        )
    if len(groups) > 1:
        raise SymphonyWalkerError(
            f"block_id '{block_id}' matched {len(groups)} nodes — expected exactly 1"
        )

    filters = []
    _collect_filters(groups[0], filters)

    if len(filters) == 0:
        raise SymphonyWalkerError(
            f"No 'filter' step found under group '{group_name}' (block_id={block_id})"
        )
    if len(filters) > 1:
        raise SymphonyWalkerError(
            f"{len(filters)} filter nodes found under group '{group_name}' — expected exactly 1"
        )
    return filters[0]


def block_tickers(symphony_json: dict, block_id: str, group_name: str) -> list[str]:
    """Sorted tickers currently in a block's filter."""
    children = _find_filter(symphony_json, block_id, group_name).get("children", [])
    return sorted(_composer_ticker(c.get("ticker", "")) for c in children)


def rebuild_block(
    symphony_json: dict,
    block_id: str,
    group_name: str,
    tickers: list[ResolvedTicker],
    is_etf: Callable[[str], bool | None],
) -> BlockDiff:
    """
    Updates only the individual stocks in a block. ETFs already there always stay, and so
    does anything is_etf cannot identify (None), since it may be a delisted ETF.
    Mutates symphony_json in-place. Finds the group node by block_id,
    finds its descendant filter node, replaces filter.children.
    Returns BlockDiff. Raises SymphonyWalkerError on any structural mismatch.
    """
    filter_node = _find_filter(symphony_json, block_id, group_name)
    children = filter_node.get("children", [])

    # Replacing the list would delete any nested logic, so only touch plain stock lists
    nested = [c.get("step") for c in children if c.get("step") != "asset"]
    if nested:
        raise SymphonyWalkerError(
            f"Filter under group '{group_name}' contains non-stock steps {sorted(set(map(str, nested)))} "
            f"— refusing to overwrite them"
        )

    existing = {_composer_ticker(c["ticker"]): c for c in children}
    wanted = {_composer_ticker(t.ticker): t for t in tickers}

    etf_status = {symbol: is_etf(symbol) for symbol in existing}
    left_alone = [symbol for symbol, etf in etf_status.items() if etf is not False]
    if len(left_alone) == len(existing):
        raise SymphonyWalkerError(
            f"Filter under group '{group_name}' has no individual stocks to update"
        )
    unknown = [s for s in left_alone if etf_status[s] is None and s not in wanted]
    if unknown:
        logger.warning(
            f"Block '{group_name}': left in place because they are not in the US symbol list "
            f"(possibly delisted): {', '.join(unknown)}"
        )
    wanted = {symbol: None for symbol in left_alone} | wanted

    # Keep existing nodes exactly as they are; only create nodes for new tickers
    filter_node["children"] = [
        existing.get(symbol) or _make_asset_node(t) for symbol, t in wanted.items()
    ]

    try:
        select_n = int(filter_node.get("select-n", 0))
    except (TypeError, ValueError):
        select_n = 0
    if len(wanted) < select_n:
        logger.warning(
            f"Block '{group_name}': filter selects {select_n} but only {len(wanted)} tickers remain"
        )

    return BlockDiff(
        block_id=block_id,
        group_name=group_name,
        added=sorted(wanted.keys() - existing.keys()),
        removed=sorted(existing.keys() - wanted.keys()),
        unchanged=len(wanted.keys() & existing.keys()) - len(left_alone),
        left_alone=sorted(left_alone),
    )
