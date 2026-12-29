"""End-to-end runs against a fake Composer that stores whatever is PUT to it."""
import copy
import json
from pathlib import Path

import pytest

import update_symphony
from fetchers import Holding

FIXTURE = json.loads((Path(__file__).parent / "fixtures" / "symphony_fragment.json").read_text())
CONFIG = {"symphonies": [{"id": "S1", "blocks": [
    {"block_id": "test-group-abc123", "group_name": "TEST BLOCK", "source_etf": "SPY", "top_n": 2}
]}]}


class FakeComposer:
    def __init__(self):
        self.tree = copy.deepcopy(FIXTURE)
        self.puts = 0
        self.edit_on_read = None   # simulate someone editing before the Nth read
        self.ignore_puts = False
        self.reads = 0

    def get(self, *_):
        self.reads += 1
        if self.reads == self.edit_on_read:
            self.tree["description"] = "edited by hand"
        return copy.deepcopy(self.tree)

    def put(self, _id, tree, *_):
        self.puts += 1
        if not self.ignore_puts:
            self.tree = copy.deepcopy(tree)

    def tickers(self):
        node = self.tree["children"][0]["children"][0]["children"][0]["children"][0]
        return [c["ticker"] for c in node["children"]]


@pytest.fixture
def composer(monkeypatch, tmp_path):
    fake = FakeComposer()
    monkeypatch.setattr(update_symphony, "OUTPUT_DIR", tmp_path)
    monkeypatch.setattr(update_symphony, "get_symphony", fake.get)
    monkeypatch.setattr(update_symphony, "put_symphony", fake.put)
    monkeypatch.setattr(update_symphony, "_load_env", lambda: ("a", "b", "c", "d"))
    monkeypatch.setattr(update_symphony.time, "sleep", lambda _: None)
    monkeypatch.setattr(update_symphony, "get_fetcher", lambda _: lambda _: [
        Holding("ZZZZ", "Not Listed", 9.0, ""),
        Holding("CASHX", "Cash ETF", 8.0, ""),
        Holding("AAPL", "Apple Inc", 1.0, "NASDAQ"),
        Holding("BRK B", "Berkshire Hathaway", 5.0, "NYSE"),
        Holding("NVDA", "NVIDIA Corp", 7.0, "NASDAQ"),
    ])
    assets = {s: {"symbol": s, "name": n, "exchange": e} for s, n, e in [
        ("AAPL", "Apple Inc", "NASDAQ"), ("NVDA", "NVIDIA Corp", "NASDAQ"),
        ("BRK.B", "Berkshire Hathaway", "NYSE"), ("CASHX", "Cash ETF", "ARCA"),
    ]}
    monkeypatch.setattr("etf_list.ETFList._load", lambda _: {
        "AAPL": False, "MSFT": False, "NVDA": False, "BRK.B": False, "CASHX": True,
    })
    monkeypatch.setattr("liquidity.Liquidity.too_new", lambda *_: [])
    monkeypatch.setattr("resolver._bulk_fetch", lambda *_: assets)
    return fake


def _run(dry_run=False):
    return update_symphony.run(CONFIG, dry_run, None, None)


def test_updates_to_the_largest_holdings_then_does_nothing(composer, tmp_path):
    assert _run() == 0
    assert composer.tickers() == ["NVDA", "BRK/B"]
    assert _run() == 0
    assert composer.puts == 1
    # The skip log holds a "→", which crashed on Windows' default encoding
    assert "→ skipped" in next(tmp_path.glob("skipped-*.log")).read_text(encoding="utf-8")


@pytest.mark.parametrize("busier, expected", [("GOOGL", ["GOOGL", "KO"]), ("GOOG", ["GOOG", "KO"])])
def test_keeps_the_most_actively_traded_share_class(busier, expected):
    from types import SimpleNamespace
    from etf_list import ETFList
    from resolver import ResolvedTicker
    etfs = ETFList()
    etfs._is_etf = {"GOOGL": False, "GOOG": False, "KO": False}
    etfs._names = {
        "GOOGL": "Alphabet Inc. - Class A Common Stock",
        "GOOG": "Alphabet Inc. - Class C Capital Stock",
        "KO": "Coca-Cola Company (The) Common Stock",
    }
    liquidity = SimpleNamespace(dollar_volume=lambda ts: {t: 9 if t == busier else 1 for t in ts})
    ranked = [ResolvedTicker(t, t, "NASDAQ", "SPY", False) for t in ("GOOGL", "GOOG", "KO")]
    assert [r.ticker for r in update_symphony._one_per_company(ranked, etfs, liquidity)] == expected


def test_new_listings_are_passed_over_for_the_next_company():
    from types import SimpleNamespace
    from resolver import ResolvedTicker
    asked = []

    def too_new(tickers, days):
        asked.append((tickers, days))
        return [t for t in tickers if t.startswith("NEW")]

    ranked = [ResolvedTicker(t, t, "NASDAQ", "QQQ", False) for t in ("NEWA", "OLDA", "NEWB", "OLDB", "OLDC")]
    top, passed = update_symphony._top_with_history(
        ranked, 2, 90, SimpleNamespace(too_new=too_new)
    )
    assert [r.ticker for r in top] == ["OLDA", "OLDB"]
    assert passed == ["NEWA", "NEWB"]
    assert asked == [(["NEWA", "OLDA"], 252), (["NEWB"], 252), (["OLDB"], 252)]
    asked.clear()
    update_symphony._top_with_history(ranked[1:2], 1, 300, SimpleNamespace(too_new=too_new))
    assert asked == [(["OLDA"], 301)]


def test_backup_holds_the_original(composer, tmp_path):
    _run()
    assert json.loads(next(tmp_path.glob("*-original.json")).read_text(encoding="utf-8")) == FIXTURE


def test_dry_run_never_writes(composer):
    assert _run(dry_run=True) == 0
    assert composer.puts == 0


def test_edit_during_run_blocks_the_write(composer):
    composer.edit_on_read = 2
    assert _run() == 1
    assert composer.puts == 0
    assert composer.tree["description"] == "edited by hand"


def test_no_write_when_etf_list_is_unavailable(composer, monkeypatch):
    def fail(_):
        raise update_symphony.ETFListError("down")
    monkeypatch.setattr("etf_list.ETFList._load", fail)
    assert _run() == 1
    assert composer.puts == 0


def test_reports_failure_when_save_did_not_take(composer):
    composer.ignore_puts = True
    assert _run() == 1
    assert composer.puts == 1


def test_two_sources_are_combined_without_repeats(composer, monkeypatch):
    funds = {
        "XLP": [Holding("AAPL", "Apple Inc", 2.0, ""), Holding("NVDA", "NVIDIA Corp", 1.0, "")],
        "XLV": [Holding("NVDA", "NVIDIA Corp", 9.0, ""), Holding("BRK B", "Berkshire Hathaway", 3.0, "")],
    }
    monkeypatch.setattr(update_symphony, "get_fetcher", lambda _: lambda etf: funds[etf])
    config = copy.deepcopy(CONFIG)
    block = config["symphonies"][0]["blocks"][0]
    del block["source_etf"], block["top_n"]
    block["sources"] = [{"source_etf": e, "top_n": 2} for e in funds]
    update_symphony.validate_config(config)
    assert update_symphony.run(config, False, None, None) == 0
    assert composer.tickers() == ["AAPL", "NVDA", "BRK/B"]


def test_dead_and_renamed_tickers_are_fixed_across_the_symphony(composer):
    composer.tree["children"][0]["children"].append({"step": "filter", "id": "f2", "children": [
        {"step": "asset", "id": "x", "ticker": t, "name": t} for t in ("OLDX", "GONE", "MSFT")
    ]})
    config = {"symphonies": [
        {"id": "S1", "blocks": [], "rename": {"OLDX": "CASHX"}, "remove": ["GONE"]}
    ]}
    update_symphony.validate_config(config)
    assert update_symphony.run(config, False, None, None) == 0
    second = composer.tree["children"][0]["children"][-1]["children"]
    assert [c["ticker"] for c in second] == ["CASHX", "MSFT"]
    assert update_symphony.run(config, False, None, None) == 0
    assert composer.puts == 1


@pytest.mark.parametrize("extra", [
    {"rename": ["A"]}, {"rename": {"A": ""}}, {"remove": "GONE"},
    {"blocks": [{"block_id": "b", "group_name": "g", "leveraged": "up"}]},
])
def test_bad_settings_are_refused(extra):
    with pytest.raises(ValueError):
        update_symphony.validate_config({"symphonies": [{"id": "S1", "blocks": []} | extra]})
