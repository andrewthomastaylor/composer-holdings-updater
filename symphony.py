import uuid
import logging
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


def _existing_uuid_map(filter_node: dict) -> dict[str, str]:
    """Extract a mapping of ticker → existing UUID from filter node children."""
    return {
        c["ticker"]: c["id"]
        for c in filter_node.get("children", [])
        if c.get("step") == "asset" and "ticker" in c
    }


def _make_asset_node(
    ticker: str, exchange: str, name: str, uuid_map: dict[str, str]
) -> dict:
    """Create an asset node, reusing UUID if ticker exists in uuid_map."""
    return {
        "id": uuid_map.get(ticker, str(uuid.uuid4())),
        "step": "asset",
        "ticker": ticker,
        "exchange": exchange,
        "name": name,
    }


def rebuild_block(
    symphony_json: dict,
    block_id: str,
    group_name: str,
    tickers: list[ResolvedTicker],
) -> BlockDiff:
    """
    Mutates symphony_json in-place. Finds the group node by block_id,
    finds its descendant filter node, replaces filter.children.
    Returns BlockDiff. Raises SymphonyWalkerError on any structural mismatch.
    """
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

    group = groups[0]
    filters = []
    _collect_filters(group, filters)

    if len(filters) == 0:
        raise SymphonyWalkerError(
            f"No 'filter' step found under group '{group_name}' (block_id={block_id})"
        )
    if len(filters) > 1:
        raise SymphonyWalkerError(
            f"{len(filters)} filter nodes found under group '{group_name}' — expected exactly 1"
        )

    filter_node = filters[0]
    old_uuid_map = _existing_uuid_map(filter_node)
    old_tickers = set(old_uuid_map.keys())
    new_tickers = {t.ticker for t in tickers}

    filter_node["children"] = [
        _make_asset_node(t.ticker, t.exchange, t.name, old_uuid_map) for t in tickers
    ]

    return BlockDiff(
        block_id=block_id,
        group_name=group_name,
        added=sorted(new_tickers - old_tickers),
        removed=sorted(old_tickers - new_tickers),
        unchanged=len(new_tickers & old_tickers),
    )
