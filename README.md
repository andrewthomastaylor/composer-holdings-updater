# Composer Symphony Updater

Keeps your [Composer](https://www.composer.trade) symphony constituent lists current by fetching current ETF holdings from provider sources and updating the relevant filter blocks via the Composer API.

## What It Does

Composer symphonies contain `filter` blocks with hardcoded stock lists. As ETF indices rebalance, those lists go stale. This tool:

1. Reads your `config.json` to find which symphony blocks to update
2. Fetches current holdings for each source ETF (iShares, SSGA, Vanguard, ARK, ProShares, Global X, or any ETF via SEC EDGAR fallback)
3. Validates each ticker against Alpaca's tradeable US equity list
4. Rebuilds the filter block with current constituents, leaving existing entries untouched
5. Saves the updated JSON locally, PUTs it back to Composer, then re-reads it to confirm the change saved

## Supported ETF Providers

| Provider | Coverage | Data Freshness |
|---|---|---|
| iShares (BlackRock) | 350+ ETFs, auto-discovered | Daily |
| SSGA / SPDR | 100+ ETFs | Daily |
| Vanguard | 80+ ETFs | Monthly |
| Nasdaq-100 | QQQ, QQQM (ranked by market value) | Daily |
| ARK Invest | ARKK, ARKW, ARKG, ARKF, ARKQ, ARKX | Daily |
| ProShares | All ProShares ETFs | Daily |
| Global X | All Global X ETFs | Daily |
| VanEck | Stock ETFs, such as MOAT | Daily |
| **Any other ETF** | Stock ETFs, via SEC EDGAR fallback | ~60 day lag or more |

Provider detection is automatic — just use any ETF ticker in your config.

## Setup

### 1. Install dependencies

```bash
pip install -r requirements.txt
```

### 2. Configure credentials

```bash
cp .env.example .env
```

Edit `.env`:

```
COMPOSER_KEY_ID=          # from Composer Settings > API Access
COMPOSER_KEY_SECRET=      # from Composer Settings > API Access
ALPACA_API_KEY=           # free paper trading account works
ALPACA_API_SECRET=
EDGAR_IDENTITY=Your Name your@email.com   # required for SEC EDGAR fallback
```

- **Composer API key**: [Composer Settings > API Access](https://app.composer.trade/settings)
- **Alpaca API key**: [Alpaca paper trading](https://alpaca.markets) (free, no funded account needed)
- **EDGAR identity**: any name + email, required by SEC for API access

### 3. Configure your symphonies

Edit `config.json`:

```json
{
  "symphonies": [
    {
      "id": "YOUR_SYMPHONY_ID",
      "blocks": [
        {
          "block_id": "UUID_OF_GROUP_NODE",
          "group_name": "SP500 TOP 100 + SPY 90D",
          "source_etf": "SPY",
          "top_n": 100
        }
      ]
    }
  ]
}
```

**Finding `block_id`**: It's the `id` field on the `group` node in your symphony JSON. Run a dry run first (see below) — the original symphony JSON is saved to `output/` where you can inspect it.

The group must hold either one filter over plain stocks, or one fixed list of plain stocks weighted equally or by inverse volatility. If a group has several filters, use the `id` of the `filter` node you want instead.

**Swapping one stock by hand**: use `replace` instead of `source_etf` and `top_n`. Conditions in the group that test the old stock are pointed at the new one, and everything else stays as it is:

```json
{"block_id": "UUID_OF_GROUP_NODE", "group_name": "The Aristocrat", "replace": {"MMM": "ITW"}}
```

**Combining ETFs**: use `sources` to build one list from several funds. A stock in more than one is used once:

```json
{"block_id": "UUID_OF_GROUP_NODE", "group_name": "Mega Cap Non Cyclical",
 "sources": [{"source_etf": "XLP", "top_n": 9}, {"source_etf": "XLV", "top_n": 10}]}
```

**Refreshing leveraged single-stock ETFs**: use `leveraged` with `long` or `short`. The list gets one fund per company from Direxion, GraniteShares, T-Rex and Defiance: the highest leverage (at least 2x), then the most actively traded. Tradr funds are used only for companies already in the list or covered by one of those four. These funds need about 36 days of prices, not a year. Other ETFs in the list, such as crypto funds, stay:

```json
{"block_id": "UUID_OF_FILTER_NODE", "group_name": "Long", "leveraged": "long"}
```

**Fixing renamed or dead tickers**: add `rename` or `remove` next to `blocks` (which can be empty). Both apply to the whole symphony, including its conditions, and to ETFs as well as stocks:

```json
{"id": "YOUR_SYMPHONY_ID", "rename": {"SHNY": "GLLD"}, "remove": ["CHX"], "blocks": []}
```

Check whether a missing ticker was only renamed before removing it. `remove` drops the ticker from lists, and an `if` that tests it is replaced by its `else`. It stops without writing if that would leave a step empty or delete further logic.

## Usage

```bash
# Preview changes without updating Composer
python update_symphony.py --dry-run

# Update all symphonies in config
python update_symphony.py

# Update one symphony
python update_symphony.py --symphony YOUR_SYMPHONY_ID

# Update one specific block
python update_symphony.py --symphony YOUR_SYMPHONY_ID --block BLOCK_UUID
```

### Example output

```
Symphony: Zt5lcECFHBUojJsmtQ3T
  Block: SP500 TOP 100 + SPY 90D
    + Added (3):   APP, CRWD, CEG
    - Removed (3): INTC, BF/B, VFC
    = Unchanged: 97
    * ETFs left alone (1): SPY
  Wrote output/Zt5lcECFHBUojJsmtQ3T-2026-05-31-093000-updated.json
  PUT to Composer API: OK
  Verified saved tickers
```

## Output Files

Each run saves to `output/` (gitignored):

- `<symphony-id>-<date>-<time>-original.json` — snapshot before any changes
- `<symphony-id>-<date>-<time>-updated.json` — updated symphony (inspect before going live)
- `skipped-<date>-<time>.log` — tickers skipped (not US-tradeable, or the US ticker belongs to a different company) with reasons

## Safety

- **All-or-nothing per symphony**: if any block fails, the entire symphony is skipped — no partial updates reach Composer
- **Original backup always saved** before any mutation
- **Dry run mode**: `--dry-run` writes JSON output but never calls the Composer PUT endpoint
- **Edit check**: just before the PUT the symphony is read again; if it was edited during the run, nothing is written
- **Save check**: after the PUT the symphony is read back, and the run fails if the tickers do not match
- **ETFs are left alone** unless you use `rename`, `remove` or `leveraged`: otherwise only individual stocks are added or removed. ETFs, ETNs and closed-end funds already in a block (such as SPY) stay and do not count toward `top_n`. Single-stock ETFs (such as CONL) stay too and are listed separately. Tickers missing from Nasdaq's symbol list are also left in place, with a warning. If the list cannot be downloaded, nothing is written
- **One share class per company**: a block gets GOOGL or GOOG, not both. The more actively traded one is used (average daily dollar volume over the last month), and the next largest company takes the free place
- **Newly listed stocks wait**: a stock is not used until it has about a year of prices, or enough for the block's ranking window if that is longer. Composer cannot backtest from before its newest stock has prices. The next largest company is used instead
- **Nested logic is protected**: a filter holding anything other than plain stocks is refused, not overwritten
- **No changes = no PUT**: if constituents are unchanged, the API call is skipped entirely

## Running Tests

```bash
pytest -v
```

## Adding a New ETF

No configuration needed for iShares, SSGA, Vanguard, ARK, ProShares, Global X, or VanEck — provider detection is automatic. Just use the ticker in your config.

For stock ETFs from other providers, the tool automatically falls back to SEC EDGAR (N-PORT filings) with a lag of ~60 days or more. The same fallback is used if the provider lookup fails; the run logs a warning with the holdings date.

## Known Limits

- Composer's own price history can be shorter than Alpaca's, which the tool checks. Run a backtest in Composer after an update: it fails if a stock has too few days for the symphony's longest window.
- A dead ticker can be reused. If a fund now has a delisted stock's old ticker, the tool sees an ETF and leaves it; use `remove`.
- The update sends only the symphony's logic tree. Composer's docs do not say what happens to the name, color, hashtag, tags or sharing when they are left out, so check those after your first live update.
- Composer has no locking, so an edit made in the moment between the edit check and the PUT can still be overwritten. The backup lets you restore the version read at the start of the run.
