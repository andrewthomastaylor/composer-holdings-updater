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
    """Recursively collect all group (or filter) nodes matching block_id."""
    if node.get("id") == block_id and node.get("step") in ("group", "filter"):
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


def _find_group(symphony_json: dict, block_id: str, group_name: str) -> dict:
    """Return the single group or filter node with this block_id, or raise SymphonyWalkerError."""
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
    return groups[0]


def _find_list(symphony_json: dict, block_id: str, group_name: str) -> dict:
    """
    Return the node holding the block's stock list, or raise SymphonyWalkerError: the
    single filter under the group or, if it has none, its single fixed list.
    """
    group = _find_group(symphony_json, block_id, group_name)

    filters = []
    _collect_filters(group, filters)

    if len(filters) == 0:
        # Only weightings that need no per-stock weight; anything else would be broken by a swap
        inner = group.get("children", [])
        if (
            len(inner) == 1
            and inner[0].get("step") in ("wt-cash-equal", "wt-inverse-vol")
            and inner[0].get("children")
            and all(c.get("step") == "asset" for c in inner[0]["children"])
        ):
            return inner[0]
        raise SymphonyWalkerError(
            f"No 'filter' step or plain stock list found under group '{group_name}' "
            f"(block_id={block_id})"
        )
    if len(filters) > 1:
        raise SymphonyWalkerError(
            f"{len(filters)} filter nodes found under group '{group_name}' — expected exactly 1"
        )
    return filters[0]


def _collect_assets(node: dict, results: list) -> None:
    """Recursively collect all asset nodes under the given node."""
    if node.get("step") == "asset":
        results.append(node)
    for child in node.get("children", []):
        _collect_assets(child, results)


def block_tickers(symphony_json: dict, block_id: str, group_name: str) -> list[str]:
    """Sorted tickers currently anywhere in a block."""
    assets = []
    _collect_assets(_find_group(symphony_json, block_id, group_name), assets)
    return sorted(_composer_ticker(a.get("ticker", "")) for a in assets)


def sort_window(symphony_json: dict, block_id: str, group_name: str) -> int:
    """Number of days a block ranks or weights over, or 0 if it does not say."""
    node = _find_list(symphony_json, block_id, group_name)
    window = (node.get("sort-by-fn-params") or {}).get("window") or node.get("sort-by-window-days")
    if node.get("step") == "wt-inverse-vol":
        window = node.get("window-days")
    return int(window or 0)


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
    finds its stock list, replaces the list's children.
    Returns BlockDiff. Raises SymphonyWalkerError on any structural mismatch.
    """
    filter_node = _find_list(symphony_json, block_id, group_name)
    children = filter_node.get("children", [])

    # Replacing the list would delete any nested logic, so only touch plain stock lists
    nested = [c.get("step") for c in children if c.get("step") != "asset"]
    if nested:
        raise SymphonyWalkerError(
            f"Filter under group '{group_name}' contains non-stock steps {sorted(set(map(str, nested)))} "
            f"— refusing to overwrite them"
        )

    # A ticker listed twice is reduced to one
    existing: dict[str, dict] = {}
    repeated = []
    for child in children:
        symbol = _composer_ticker(child["ticker"])
        if symbol in existing:
            repeated.append(f"{symbol} (listed twice)")
        else:
            existing[symbol] = child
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
        removed=sorted(existing.keys() - wanted.keys()) + repeated,
        unchanged=len(wanted.keys() & existing.keys()) - len(left_alone),
        left_alone=sorted(left_alone),
    )


def _swap_in(value, old: str, new: str):
    """
    Copy of a condition with one ticker changed. Newer symphonies repeat each condition as
    a nested "condition" object that has its own "ticker" and "tickers" fields.
    """
    if isinstance(value, list):
        return [_swap_in(v, old, new) for v in value]
    if not isinstance(value, dict):
        return value
    result = {k: _swap_in(v, old, new) for k, v in value.items()}
    if isinstance(result.get("ticker"), str) and _composer_ticker(result["ticker"]) == old:
        result["ticker"] = new
    if isinstance(result.get("tickers"), list):
        result["tickers"] = [
            new if isinstance(t, str) and _composer_ticker(t) == old else t
            for t in result["tickers"]
        ]
    return result


def _swap_conditions(node: dict, old: str, new: str) -> None:
    """Point every condition under the node that tests one ticker at another."""
    for side in ("lhs-val", "rhs-val"):
        if isinstance(node.get(side), str) and _composer_ticker(node[side]) == old:
            node[side] = new
    if isinstance(node.get("condition"), dict):
        node["condition"] = _swap_in(node["condition"], old, new)
    for child in node.get("children", []):
        _swap_conditions(child, old, new)


def swap_ticker(
    symphony_json: dict, block_id: str, group_name: str, old: str, new: ResolvedTicker
) -> BlockDiff:
    """
    Put one stock in another's place, both where it is bought and in any condition in the
    group that tests it, keeping everything around it. Mutates symphony_json.
    Does nothing if the swap was already made.
    """
    old, symbol = _composer_ticker(old), _composer_ticker(new.ticker)
    present = block_tickers(symphony_json, block_id, group_name)
    diff = BlockDiff(block_id=block_id, group_name=group_name, unchanged=len(present))
    if old not in present and symbol in present:
        return diff
    if present.count(old) != 1 or symbol in present:
        raise SymphonyWalkerError(
            f"Cannot replace {old} with {symbol} under group '{group_name}': expected {old} "
            f"exactly once and {symbol} not at all"
        )

    group = _find_group(symphony_json, block_id, group_name)
    _swap_conditions(group, old, symbol)
    assets = []
    _collect_assets(group, assets)
    node = next(a for a in assets if _composer_ticker(a["ticker"]) == old)
    weight = {"weight": node["weight"]} if "weight" in node else {}
    node.clear()
    node.update(_make_asset_node(new) | weight)
    diff.added, diff.removed = [symbol], [old]
    diff.unchanged -= 1
    return diff


def all_tickers(symphony_json: dict) -> list[str]:
    """Sorted tickers bought anywhere in the symphony."""
    assets = []
    _collect_assets(symphony_json, assets)
    return sorted(_composer_ticker(a.get("ticker", "")) for a in assets)


def _tests(node: dict, ticker: str) -> bool:
    """True if the node's own condition mentions the ticker."""
    if any(
        isinstance(node.get(side), str) and _composer_ticker(node[side]) == ticker
        for side in ("lhs-val", "rhs-val")
    ):
        return True
    condition = node.get("condition")
    return isinstance(condition, dict) and _swap_in(condition, ticker, "") != condition


def _mentions(node: dict, ticker: str) -> bool:
    """True if the ticker is bought or tested anywhere under the node."""
    if node.get("step") == "asset" and _composer_ticker(node.get("ticker", "")) == ticker:
        return True
    return _tests(node, ticker) or any(_mentions(c, ticker) for c in node.get("children", []))


def rename_ticker(symphony_json: dict, old: str, new: ResolvedTicker) -> BlockDiff:
    """
    Follow a ticker change (SHNY became GLLD) everywhere it is bought or tested. ETFs are
    allowed, since it is the same security. Mutates symphony_json. Does nothing if the old
    ticker is not there.
    """
    old, symbol = _composer_ticker(old), _composer_ticker(new.ticker)
    diff = BlockDiff(block_id="", group_name=f"Renamed {old} to {symbol}")
    if not _mentions(symphony_json, old):
        return diff

    def rename(node: dict) -> None:
        bought = [
            _composer_ticker(c["ticker"]) for c in node.get("children", [])
            if c.get("step") == "asset"
        ]
        if old in bought and symbol in bought:
            raise SymphonyWalkerError(
                f"Cannot rename {old}: {symbol} is already in the same list. Use remove instead"
            )
        for child in node.get("children", []):
            if child.get("step") == "asset" and _composer_ticker(child["ticker"]) == old:
                fresh = _make_asset_node(new)
                child.pop("exchange", None)
                child.update({k: v for k, v in fresh.items() if k != "id"})
            rename(child)

    rename(symphony_json)
    _swap_conditions(symphony_json, old, symbol)
    diff.added, diff.removed = [symbol], [old]
    return diff


def remove_ticker(symphony_json: dict, ticker: str) -> BlockDiff:
    """
    Take a closed or delisted ticker out of the whole symphony. In a list it is dropped. An
    "if" that tests it, and only buys tickers when true, is replaced by its "else" (or dropped,
    when the "if" is itself one choice in a filter). Anything else needs a person to decide,
    so it raises SymphonyWalkerError. Mutates symphony_json.
    """
    ticker = _composer_ticker(ticker)
    diff = BlockDiff(block_id="", group_name=f"Removed {ticker}")
    if not _mentions(symphony_json, ticker):
        return diff

    def clean(node: dict) -> None:
        children = []
        for child in node.get("children", []):
            if child.get("step") == "asset" and _composer_ticker(child["ticker"]) == ticker:
                if node.get("step") not in ("filter", "wt-cash-equal", "wt-inverse-vol"):
                    raise SymphonyWalkerError(
                        f"Cannot remove {ticker}: a '{node.get('step')}' step depends on it"
                    )
                continue
            branches = child.get("children", []) if child.get("step") == "if" else []
            if any(_tests(b, ticker) for b in branches):
                when_true = [b for b in branches if not b.get("is-else-condition?")]
                otherwise = [b for b in branches if b.get("is-else-condition?")]
                if (
                    len(when_true) != 1 or len(otherwise) != 1
                    or any(c.get("step") != "asset" for c in when_true[0].get("children", []))
                ):
                    raise SymphonyWalkerError(
                        f"Cannot remove {ticker}: a condition that tests it leads to more logic"
                    )
                if node.get("step") != "filter":
                    clean(otherwise[0])
                    children += otherwise[0]["children"]
                continue
            clean(child)
            children.append(child)
        if node.get("children") and not children:
            raise SymphonyWalkerError(f"Cannot remove {ticker}: a step would be left empty")
        if "children" in node:
            node["children"] = children

    clean(symphony_json)
    diff.removed = [ticker]
    return diff
