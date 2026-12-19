from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from sim.feed import QuoteFeed
from sim.market import unsettled_cash
from sim.commands import dispatch, parse_command
from sim.tests.test_commands import _FakeFeed, _make_engine


def test_old_quote_only_for_valuation(monkeypatch):
    feed = QuoteFeed(cache_ttl_sec=0)
    monkeypatch.setattr(feed, "_fetch", lambda symbols: {"2330.TW": 600})
    assert feed.matching_quotes(["2330.TW"])
    monkeypatch.setattr(feed, "_fetch", lambda symbols: {})
    assert feed.get_quotes(["2330.TW"]) == {"2330.TW": 600}
    assert not feed.matching_quotes(["2330.TW"])


def test_old_market_timestamp_rejected_even_after_fetch(monkeypatch):
    feed = QuoteFeed()
    feed._bar_times["2330.TW"] = datetime.now(ZoneInfo("Asia/Taipei")) - timedelta(hours=1)
    monkeypatch.setattr(feed, "_fetch", lambda symbols: {"2330.TW": 600})
    assert not feed.matching_quotes(["2330.TW"])


def test_manual_order_feedback(tmp_path, monkeypatch):
    engine = _make_engine(tmp_path)
    feed = _FakeFeed({"2330.TW": 600})
    monkeypatch.setattr("sim.commands.should_run_now", lambda: False)
    assert "盤中零股" in dispatch(parse_command("/buy 2330.TW 100"), engine, feed)
    assert "升降單位" in dispatch(parse_command("/buy 2330.TW 100 limit 600.6"), engine, feed)
    assert not engine.pending_orders
    assert "盤外待撮合" in dispatch(parse_command("/buy 2330.TW 1000"), engine, feed)
    assert not engine.account.positions


def test_settlement_after_weekend_and_holiday():
    fill = dict(filled_at="2026-02-26T10:00:00", side="SELL", price=600, qty=100, fee=85, tax=180)
    due = date(2026, 3, 3)
    assert unsettled_cash([fill], date(2026, 3, 2)) == {due: 59735}
    assert not unsettled_cash([fill], due)
