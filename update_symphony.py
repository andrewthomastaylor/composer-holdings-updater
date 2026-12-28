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
from fetchers import FetcherValidationError, get_fetcher
from liquidity import Liquidity, LiquidityError
from resolver import AlpacaAuthError, ResolvedTicker, Resolver
from symphony import SymphonyWalkerError, block_tickers, rebuild_block, BlockDiff

load_dotenv()
logging.basicConfig(level=logging.INFO, format="%(levelname)s  %(message)s")
logger = logging.getLogger(__name__)

OUTPUT_DIR = Path("output")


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
        for j, block in enumerate(sym["blocks"]):
            for field in ("block_id", "group_name", "source_etf", "top_n"):
                if field not in block:
                    raise ValueError(
                        f"Symphony '{sym['id']}', block {j} missing '{field}'"
                    )
            top_n = block["top_n"]
            if isinstance(top_n, bool) or not isinstance(top_n, int) or top_n < 1:
                raise ValueError(
                    f"Symphony '{sym['id']}', block {j}: top_n must be a whole number of 1 or more"
                )
            all_block_ids.append(block["block_id"])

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

        for block_cfg in blocks:
            etf = block_cfg["source_etf"]
            top_n = block_cfg["top_n"]
            block_id = block_cfg["block_id"]
            group_name = block_cfg["group_name"]

            # Fetch holdings
            try:
                fetcher = get_fetcher(etf)
                holdings = fetcher(etf)
            except (ValueError, FetcherValidationError) as e:
                logger.error(f"Block '{group_name}': fetch error — {e}")
                symphony_failed = True
                break
            except Exception as e:
                logger.error(f"Block '{group_name}': unexpected fetch error — {e}")
                symphony_failed = True
                break

            # Resolve to US tickers
            try:
                resolved, skip_lines = resolver.resolve(holdings, etf)
            except AlpacaAuthError as e:
                logger.error(f"Alpaca auth error — aborting run: {e}")
                return 1
            except Exception as e:
                logger.error(f"Block '{group_name}': resolver error — {e}")
                symphony_failed = True
                break

            all_skip_lines.extend(skip_lines)

            # Only individual stocks are added; a fund's own ETF holdings are not
            try:
                resolved = [r for r in resolved if not etfs.is_etf(r.ticker)]
            except ETFListError as e:
                logger.error(f"Block '{group_name}': cannot tell ETFs from stocks — {e}")
                symphony_failed = True
                break

            # Sort by original weight, take top_n
            resolved.sort(key=lambda r: r.weight, reverse=True)
            try:
                resolved = _one_per_company(resolved, etfs, liquidity)[:top_n]
            except LiquidityError as e:
                logger.error(f"Block '{group_name}': cannot choose between share classes — {e}")
                symphony_failed = True
                break

            if not resolved:
                logger.error(f"Block '{group_name}': 0 tradeable tickers — aborting symphony")
                symphony_failed = True
                break

            if len(resolved) < top_n:
                logger.warning(
                    f"Block '{group_name}': {len(resolved)} tickers available (requested {top_n})"
                )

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
