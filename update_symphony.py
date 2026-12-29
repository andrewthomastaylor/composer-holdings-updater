#!/usr/bin/env python3
import argparse
import copy
import json
import logging
import os
import sys
import time
from datetime import datetime
from pathlib import Path

from dotenv import load_dotenv

from composer_api import ComposerAuthError, ComposerAPIError, get_symphony, put_symphony
from etf_list import ETFList, ETFListError
from fetchers import FetcherValidationError, Holding, get_fetcher
from leveraged import describe, pick as pick_leveraged
from liquidity import Liquidity
from resolver import AlpacaAuthError, ResolvedTicker, Resolver
from symphony import (
    BlockDiff, SymphonyWalkerError, all_tickers, block_tickers, rebuild_block, remove_ticker,
    rename_ticker, sort_window, swap_ticker,
)

load_dotenv()
logging.basicConfig(level=logging.INFO, format="%(levelname)s  %(message)s")
logger = logging.getLogger(__name__)

OUTPUT_DIR = Path("output")
# About a year of trading days. A backtest can start no earlier than its newest stock allows
MIN_HISTORY_DAYS = 252


def validate_config(
    config: dict,
    symphony_filter: str = None,
    block_filter: str = None,
) -> None:
    if "symphonies" not in config or not isinstance(config["symphonies"], list):
        raise ValueError("config.json must have a 'symphonies' list")

    all_block_ids = []
    for i, sym in enumerate(config["symphonies"]):
        if "id" not in sym:
            raise ValueError(f"Symphony at index {i} missing 'id'")
        if "blocks" not in sym or not isinstance(sym["blocks"], list):
            raise ValueError(f"Symphony '{sym['id']}' missing 'blocks' list")
        rename, remove = sym.get("rename", {}), sym.get("remove", [])
        if not isinstance(rename, dict) or not all(
            isinstance(t, str) and t for pair in rename.items() for t in pair
        ):
            raise ValueError(f'Symphony \'{sym["id"]}\': rename must look like {{"OLD": "NEW"}}')
        if not isinstance(remove, list) or not all(isinstance(t, str) and t for t in remove):
            raise ValueError(f'Symphony \'{sym["id"]}\': remove must look like ["OLD"]')
        for j, block in enumerate(sym["blocks"]):
            kinds = [k for k in ("source_etf", "sources", "replace", "leveraged") if k in block]
            if len(kinds) > 1:
                raise ValueError(f"Symphony '{sym['id']}', block {j}: use only one of {kinds}")
            kind = kinds[0] if kinds else "source_etf"
            for field in ("block_id", "group_name", kind):
                if field not in block:
                    raise ValueError(
                        f"Symphony '{sym['id']}', block {j} missing '{field}'"
                    )
            all_block_ids.append(block["block_id"])
            if kind == "leveraged":
                if block["leveraged"] not in ("long", "short"):
                    raise ValueError(
                        f"Symphony '{sym['id']}', block {j}: leveraged must be long or short"
                    )
                continue
            if kind == "replace":
                pairs = block["replace"]
                if not isinstance(pairs, dict) or not pairs or not all(
                    isinstance(t, str) and t for pair in pairs.items() for t in pair
                ):
                    raise ValueError(
                        f"Symphony '{sym['id']}', block {j}: replace must look like "
                        f'{{"OLD": "NEW"}}'
                    )
                continue
            sources = block["sources"] if kind == "sources" else [block]
            if not isinstance(sources, list) or not sources:
                raise ValueError(f"Symphony '{sym['id']}', block {j}: sources must be a list")
            for source in sources:
                for field in ("source_etf", "top_n"):
                    if field not in source:
                        raise ValueError(
                            f"Symphony '{sym['id']}', block {j} missing '{field}'"
                        )
                top_n = source["top_n"]
                if isinstance(top_n, bool) or not isinstance(top_n, int) or top_n < 1:
                    raise ValueError(
                        f"Symphony '{sym['id']}', block {j}: top_n must be a whole number of 1 or more"
                    )

    dupes = {bid for bid in all_block_ids if all_block_ids.count(bid) > 1}
    if dupes:
        raise ValueError(f"Duplicate block_ids in config: {dupes}")

    if symphony_filter and not any(s["id"] == symphony_filter for s in config["symphonies"]):
        raise ValueError(f"--symphony '{symphony_filter}' not found in config.json")

    if block_filter and symphony_filter:
        sym = next(s for s in config["symphonies"] if s["id"] == symphony_filter)
        if not any(b["block_id"] == block_filter for b in sym["blocks"]):
            raise ValueError(
                f"--block '{block_filter}' not found in symphony '{symphony_filter}'"
            )


def _load_env() -> tuple[str, str, str, str]:
    keys = ("COMPOSER_KEY_ID", "COMPOSER_KEY_SECRET", "ALPACA_API_KEY", "ALPACA_API_SECRET")
    values = [os.getenv(k, "") for k in keys]
    missing = [k for k, v in zip(keys, values) if not v]
    if missing:
        raise ValueError(f"Missing environment variables: {', '.join(missing)}")
    return values[0], values[1], values[2], values[3]


def _print_diff(diff: BlockDiff, etfs: ETFList) -> None:
    print(f"  Block: {diff.group_name}")
    if diff.added:
        print(f"    + Added ({len(diff.added)}):   {', '.join(diff.added)}")
    if diff.removed:
        print(f"    - Removed ({len(diff.removed)}): {', '.join(diff.removed)}")
    print(f"    = Unchanged: {diff.unchanged}")
    if diff.left_alone:
        single = [t for t in diff.left_alone if etfs.is_single_stock_etf(t)]
        other = [t for t in diff.left_alone if t not in single]
        if other:
            print(f"    * ETFs left alone ({len(other)}): {', '.join(other)}")
        if single:
            print(f"    * Single-stock ETFs left alone ({len(single)}): {', '.join(single)}")


def _one_per_company(
    ranked: list[ResolvedTicker], etfs: ETFList, liquidity: Liquidity
) -> list[ResolvedTicker]:
    """
    Keep one share class per company (GOOGL or GOOG, not both): the most actively
    traded one. The next company down then takes the free place.
    """
    companies: dict[str, list[ResolvedTicker]] = {}
    for r in ranked:
        companies.setdefault(etfs.company(r.ticker), []).append(r)

    shared = [r.ticker for group in companies.values() if len(group) > 1 for r in group]
    volume = liquidity.dollar_volume(shared) if shared else {}
    return [
        group[0] if len(group) == 1 else max(group, key=lambda r: volume[r.ticker])
        for group in companies.values()
    ]


def _top_with_history(
    ranked: list[ResolvedTicker], top_n: int, window: int, liquidity: Liquidity
) -> tuple[list[ResolvedTicker], list[str]]:
    """
    The top_n stocks, passing over any without a year of prices, or without enough for the
    block's ranking window if that is longer. Returns (stocks, passed over).
    """
    passed_over: list[str] = []
    checked: set[str] = set()
    while True:
        top = [r for r in ranked if r.ticker not in passed_over][:top_n]
        new = [r.ticker for r in top if r.ticker not in checked]
        if not new:
            return top, passed_over
        checked.update(new)
        # One extra day: a return needs the price before it
        passed_over += liquidity.too_new(new, max(window + 1, MIN_HISTORY_DAYS))


def _sources(block_cfg: dict) -> list[tuple[str, int]]:
    """The (ETF, number of stocks) pairs a block is built from."""
    if "sources" in block_cfg:
        return [(s["source_etf"], s["top_n"]) for s in block_cfg["sources"]]
    return [(block_cfg["source_etf"], block_cfg["top_n"])]


def _pick(
    etf: str, top_n: int, window: int, group_name: str,
    resolver: Resolver, etfs: ETFList, liquidity: Liquidity,
) -> tuple[list[ResolvedTicker], list[str]]:
    """The top_n individual stocks of an ETF, largest first. Returns (stocks, skip log lines)."""
    resolved, skip_lines = resolver.resolve(get_fetcher(etf)(etf), etf)
    # Only individual stocks are added; a fund's own ETF holdings are not
    resolved = [r for r in resolved if not etfs.is_etf(r.ticker)]
    resolved.sort(key=lambda r: r.weight, reverse=True)
    stocks, passed_over = _top_with_history(
        _one_per_company(resolved, etfs, liquidity), top_n, window, liquidity
    )
    if passed_over:
        logger.warning(
            f"Block '{group_name}': under a year of prices (or too new to rank), "
            f"not used: {', '.join(passed_over)}"
        )
    if not stocks:
        raise FetcherValidationError(f"0 tradeable tickers from {etf}")
    if len(stocks) < top_n:
        logger.warning(
            f"Block '{group_name}': {len(stocks)} tickers available from {etf} (requested {top_n})"
        )
    return stocks, skip_lines


def _swap(
    tree: dict, block_cfg: dict, resolver: Resolver, etfs: ETFList
) -> list[BlockDiff]:
    """Make the hand-picked replacements for one block. Both sides must be individual stocks."""
    diffs = []
    for old, new in block_cfg["replace"].items():
        for ticker in (old, new):
            if etfs.is_etf(ticker.replace("/", ".")) is not False:
                raise SymphonyWalkerError(f"{ticker} is not a known individual stock")
        found, _ = resolver.resolve([Holding(new, new, 1.0, "")], "replace")
        if len(found) != 1:
            raise SymphonyWalkerError(f"{new} is not tradeable")
        diffs.append(
            swap_ticker(tree, block_cfg["block_id"], block_cfg["group_name"], old, found[0])
        )
    return diffs


def _whole_symphony(
    tree: dict, sym_config: dict, resolver: Resolver
) -> list[BlockDiff]:
    """Follow ticker changes and take out dead tickers, everywhere in the symphony."""
    diffs = []
    for old, new in sym_config.get("rename", {}).items():
        found, _ = resolver.resolve([Holding(new, new, 1.0, "")], "rename")
        if len(found) != 1:
            raise SymphonyWalkerError(f"{new} is not tradeable")
        diffs.append(rename_ticker(tree, old, found[0]))
    diffs += [remove_ticker(tree, ticker) for ticker in sym_config.get("remove", [])]
    return [d for d in diffs if d.added or d.removed]


def _leveraged(
    tree: dict, block_cfg: dict, resolver: Resolver, etfs: ETFList, liquidity: Liquidity
) -> BlockDiff:
    """Refresh a list of leveraged single-stock ETFs. Other live ETFs in it are left alone."""
    block_id, group_name = block_cfg["block_id"], block_cfg["group_name"]
    current = block_tickers(tree, block_id, group_name)
    funds = pick_leveraged(
        block_cfg["leveraged"], current, resolver.tradeable(), etfs, liquidity
    )
    if not funds:
        raise SymphonyWalkerError("no leveraged single-stock ETFs found")
    found, _ = resolver.resolve([Holding(t, t, 1.0, "") for t in funds], "leveraged")
    return rebuild_block(
        tree, block_id, group_name, found,
        lambda t: bool(etfs.is_etf(t)) and describe(t, etfs) is None,
    )


def _verify_saved(
    symphony_id: str, expected: dict, blocks: list[dict], key_id: str, key_secret: str
) -> list[str]:
    """Re-read the symphony after a PUT. Returns the names of blocks that did not save."""
    mismatched = []
    for attempt in range(3):
        if attempt:
            time.sleep(2)
        saved = get_symphony(symphony_id, key_id, key_secret)
        mismatched = [
            b["group_name"] for b in blocks
            if block_tickers(saved, b["block_id"], b["group_name"])
            != block_tickers(expected, b["block_id"], b["group_name"])
        ]
        if not mismatched and all_tickers(saved) != all_tickers(expected):
            mismatched = ["the whole symphony"]
        if not mismatched:
            break
    return mismatched


def run(
    config: dict,
    dry_run: bool,
    symphony_filter: str,
    block_filter: str,
) -> int:
    """Orchestrate all symphonies. Returns 0 on full success, 1 if any symphony failed."""
    composer_key_id, composer_key_secret, alpaca_key, alpaca_secret = _load_env()
    resolver = Resolver(alpaca_key, alpaca_secret)
    etfs = ETFList()
    liquidity = Liquidity(alpaca_key, alpaca_secret)
    # Time included so a second run on the same day cannot overwrite the first backup
    stamp = datetime.now().strftime("%Y-%m-%d-%H%M%S")

    OUTPUT_DIR.mkdir(exist_ok=True)
    all_skip_lines: list[str] = []
    had_failure = False

    symphonies = config["symphonies"]
    if symphony_filter:
        symphonies = [s for s in symphonies if s["id"] == symphony_filter]

    for sym_config in symphonies:
        symphony_id = sym_config["id"]
        print(f"\nSymphony: {symphony_id}")

        # GET
        try:
            symphony_json = get_symphony(symphony_id, composer_key_id, composer_key_secret)
        except ComposerAuthError as e:
            logger.error(f"Auth error — aborting run: {e}")
            return 1
        except Exception as e:
            logger.error(f"GET failed for {symphony_id}: {e}")
            had_failure = True
            continue

        # Backup original
        original_path = OUTPUT_DIR / f"{symphony_id}-{stamp}-original.json"
        try:
            original_path.write_text(json.dumps(symphony_json, indent=2), encoding="utf-8")
        except OSError as e:
            logger.error(f"Could not write backup for {symphony_id}: {e}")
            had_failure = True
            continue

        updated_json = copy.deepcopy(symphony_json)
        blocks = sym_config["blocks"]
        if block_filter:
            blocks = [b for b in blocks if b["block_id"] == block_filter]

        symphony_failed = False
        diffs: list[BlockDiff] = []

        if not block_filter:
            try:
                diffs += _whole_symphony(updated_json, sym_config, resolver)
            except AlpacaAuthError as e:
                logger.error(f"Alpaca auth error — aborting run: {e}")
                return 1
            except Exception as e:
                logger.error(f"Symphony {symphony_id}: {e} — no PUT performed")
                had_failure = True
                continue

        for block_cfg in blocks:
            if "replace" in block_cfg or "leveraged" in block_cfg:
                try:
                    if "replace" in block_cfg:
                        diffs += _swap(updated_json, block_cfg, resolver, etfs)
                    else:
                        diffs.append(
                            _leveraged(updated_json, block_cfg, resolver, etfs, liquidity)
                        )
                except AlpacaAuthError as e:
                    logger.error(f"Alpaca auth error — aborting run: {e}")
                    return 1
                except Exception as e:
                    logger.error(f"Block '{block_cfg['group_name']}': {e}")
                    symphony_failed = True
                    break
                continue

            block_id = block_cfg["block_id"]
            group_name = block_cfg["group_name"]
            picked: dict[str, ResolvedTicker] = {}  # a stock in two sources is used once
            try:
                window = sort_window(updated_json, block_id, group_name)
                for etf, top_n in _sources(block_cfg):
                    stocks, skip_lines = _pick(
                        etf, top_n, window, group_name, resolver, etfs, liquidity
                    )
                    all_skip_lines.extend(skip_lines)
                    for r in stocks:
                        picked.setdefault(r.ticker, r)
            except AlpacaAuthError as e:
                logger.error(f"Alpaca auth error — aborting run: {e}")
                return 1
            except Exception as e:
                logger.error(f"Block '{group_name}': {e}")
                symphony_failed = True
                break
            resolved = list(picked.values())

            # Rebuild block
            try:
                diff = rebuild_block(updated_json, block_id, group_name, resolved, etfs.is_etf)
                diffs.append(diff)
            except SymphonyWalkerError as e:
                logger.error(f"Block '{group_name}': walker error — {e}")
                symphony_failed = True
                break

        if symphony_failed:
            logger.error(f"Symphony {symphony_id}: FAILED — no PUT performed")
            had_failure = True
            continue

        # Print diffs
        for diff in diffs:
            _print_diff(diff, etfs)

        total_changes = sum(len(d.added) + len(d.removed) for d in diffs)
        if total_changes == 0:
            print(f"  No changes — skipping PUT")
            continue

        # Write updated JSON
        updated_path = OUTPUT_DIR / f"{symphony_id}-{stamp}-updated.json"
        try:
            updated_path.write_text(json.dumps(updated_json, indent=2), encoding="utf-8")
            print(f"  Wrote {updated_path}")
        except OSError as e:
            logger.error(f"Could not write updated JSON for {symphony_id}: {e}")
            had_failure = True
            continue

        # PUT
        if dry_run:
            print(f"  [dry-run] Skipping PUT")
        else:
            try:
                # The PUT replaces the whole tree, so stop if it was edited since we read it
                latest = get_symphony(symphony_id, composer_key_id, composer_key_secret)
                if latest != symphony_json:
                    logger.error(
                        f"Symphony {symphony_id} was edited in Composer during this run — "
                        f"no PUT performed. Run again to pick up the edit."
                    )
                    had_failure = True
                    continue

                put_symphony(symphony_id, updated_json, composer_key_id, composer_key_secret)
                print(f"  PUT to Composer API: OK")
            except ComposerAuthError as e:
                logger.error(f"Auth error — aborting run: {e}")
                return 1
            except (ComposerAPIError, Exception) as e:
                logger.error(f"PUT failed for {symphony_id}: {e}")
                had_failure = True
                continue

            try:
                mismatched = _verify_saved(
                    symphony_id, updated_json, blocks, composer_key_id, composer_key_secret
                )
            except Exception as e:
                logger.error(
                    f"Symphony {symphony_id} was sent but could not be checked: {e}. "
                    f"Check it in Composer. Backup: {original_path}"
                )
                had_failure = True
                continue
            if mismatched:
                logger.error(
                    f"Symphony {symphony_id}: saved tickers do not match for "
                    f"{', '.join(mismatched)}. Check it in Composer. Backup: {original_path}"
                )
                had_failure = True
            else:
                print(f"  Verified saved tickers")

    # Write skip log
    if all_skip_lines:
        skip_path = OUTPUT_DIR / f"skipped-{stamp}.log"
        try:
            skip_path.write_text("\n".join(all_skip_lines) + "\n", encoding="utf-8")
            print(f"\nSkip log: {skip_path} ({len(all_skip_lines)} entries)")
        except OSError as e:
            logger.warning(f"Could not write skip log: {e}")

    return 1 if had_failure else 0


def main():
    parser = argparse.ArgumentParser(
        description="Update Composer symphony constituents from ETF holdings"
    )
    parser.add_argument("--dry-run", action="store_true", help="Write JSON but skip PUT")
    parser.add_argument("--symphony", help="Update only this symphony ID")
    parser.add_argument("--block", help="Update only this block_id (requires --symphony)")
    args = parser.parse_args()

    if args.block and not args.symphony:
        parser.error("--block requires --symphony")

    try:
        with open("config.json") as f:
            config = json.load(f)
    except FileNotFoundError:
        logger.error("config.json not found in current directory")
        sys.exit(1)
    except json.JSONDecodeError as e:
        logger.error(f"config.json is invalid JSON: {e}")
        sys.exit(1)

    try:
        validate_config(config, args.symphony, args.block)
    except ValueError as e:
        logger.error(f"Config error: {e}")
        sys.exit(1)

    sys.exit(run(config, args.dry_run, args.symphony, args.block))


if __name__ == "__main__":
    main()
