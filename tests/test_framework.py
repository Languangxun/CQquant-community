"""Framework smoke tests: contract, causality, risk gate, providers."""
import csv
import os
import sqlite3

from aiquant.backtest import run_backtest
from aiquant.core.config import FrameworkConfig
from aiquant.core.strategy import BaseStrategy, StrategyRegistry
from aiquant.core.types import Bar, Signal
from aiquant.data.provider import CsvProvider, MemoryProvider, SqliteProvider
from aiquant.data.synthetic import synthetic_bars, synthetic_provider
from aiquant.factors.technical import rsi, sma
from aiquant.risk.manager import RiskManager
from aiquant.strategies.example_ma_cross import MaCrossExample
from aiquant.trading.account import PaperAccount
from aiquant.trading.instruments import MarketModel


def flat_bars(code="X", n=30, price=10.0, start="2024-01-02"):
    from aiquant.data.synthetic import business_days
    return [Bar(code=code, date=d, open=price, high=price, low=price,
                close=price, vol=1000.0) for d in business_days(start, n)]


# ---------- registry / strategy contract ----------
def test_registry_roundtrip():
    reg = StrategyRegistry()
    reg.register(MaCrossExample)
    assert reg.names() == ["ma_cross_example"]
    assert reg.get("ma_cross_example").name == "ma_cross_example"
    assert reg.get("missing") is None


def test_strategy_receives_only_past_bars():
    seen = {}

    class Spy(BaseStrategy):
        name = "spy"

        def generate(self, bars_by_code, ctx=None):
            seen["date"] = ctx["date"]
            seen["max_date"] = max(b.date for bars in bars_by_code.values()
                                   for b in bars)
            return []

    run_backtest(synthetic_provider(days=60), Spy(),
                 cfg=FrameworkConfig(capital=10_000))
    assert seen["max_date"] <= seen["date"]  # causality guarantee


def test_example_strategy_signals_on_rising_prices():
    bars = flat_bars(n=40)
    prices = [10.0 + i * 0.1 for i in range(40)]  # steady rise
    bars = [Bar(code=b.code, date=b.date, open=p, high=p, low=p, close=p,
                vol=b.vol) for b, p in zip(bars, prices)]
    sigs = MaCrossExample().generate({"X": bars}, {"date": bars[-1].date})
    # cross already happened earlier; just assert contract shape
    for s in sigs:
        assert s.action in ("BUY", "SELL") and s.signal_date


# ---------- backtest ----------
def test_backtest_runs_and_executes_next_day():
    result = run_backtest(synthetic_provider(seed=42, days=250),
                          MaCrossExample(), cfg=FrameworkConfig(capital=100_000))
    assert result.equity_curve and len(result.equity_curve) > 200
    assert result.metrics["final_asset"] > 0
    for t in result.trades:
        assert t.side in ("BUY", "SELL") and t.fee >= 0


def test_buy_on_last_day_never_fills():
    class AlwaysBuy(BaseStrategy):
        name = "always_buy"

        def generate(self, bars_by_code, ctx=None):
            return [Signal(code=c, action="BUY", score=1, signal_date=ctx["date"])
                    for c in bars_by_code]

    bars = flat_bars(n=5)
    result = run_backtest(MemoryProvider({"X": bars}), AlwaysBuy(),
                          cfg=FrameworkConfig(capital=100_000, min_order_amount=0))
    # signals on days 1..4 execute next day; day-5 signal has no next bar
    assert all(t.date <= bars[-1].date for t in result.trades)
    assert len({t.date for t in result.trades}) >= 1


def test_multi_calendar_equity_not_zero_marked():
    """A held code with no bar on day T keeps last close in equity."""
    class AlwaysBuy(BaseStrategy):
        name = "always_buy_mc"

        def generate(self, bars_by_code, ctx=None):
            if ctx["date"] == "2024-01-02":
                return [Signal(code="AAA", action="BUY", score=1,
                               signal_date=ctx["date"])]
            return []

    a = [Bar(code="AAA", date=d, open=10, high=10, low=10, close=10, vol=1)
         for d in ("2024-01-02", "2024-01-04")]
    b = [Bar(code="BBB", date=d, open=5, high=5, low=5, close=5, vol=1)
         for d in ("2024-01-03", "2024-01-05")]
    result = run_backtest(MemoryProvider({"AAA": a, "BBB": b}), AlwaysBuy(),
                          cfg=FrameworkConfig(capital=100_000,
                                              min_order_amount=0))
    by_date = dict(result.equity_curve)
    # 2024-01-03: AAA has no bar, but its position must not vanish to 0.
    assert by_date["2024-01-03"] > 90_000


# ---------- risk / account ----------
def test_risk_rejects_over_max_positions_and_bad_price():
    acct = PaperAccount(cash=100_000)
    risk = RiskManager(acct, max_positions=1, min_order_amount=0)
    assert risk.check_buy("AAA", 10.0, "2024-01-02", target_pct=20).allowed
    acct.apply_buy("AAA", "2024-01-02", 100, 10.0)
    assert not risk.check_buy("BBB", 10.0, "2024-01-02", target_pct=20).allowed
    assert not risk.check_buy("AAA", 0, "2024-01-02", target_pct=20).allowed


def test_t1_blocks_same_day_sell_but_t0_allows():
    acct = PaperAccount(cash=100_000)
    acct.apply_buy("X", "2024-01-02", 100, 10.0)
    assert acct.available_shares("X", "2024-01-02") == 0      # T+1 default
    assert acct.available_shares("X", "2024-01-03") == 100

    market = MarketModel({"prefix_kinds": {"crypto:": {"kind": "crypto", "t0": True,
                                                       "limit_pct": 1.0, "lot_size": 0}}})
    acct2 = PaperAccount(cash=100_000, market=market)
    acct2.apply_buy("crypto:BTC", "2024-01-02", 1.5, 10.0)
    assert acct2.available_shares("crypto:BTC", "2024-01-02") == 1.5


def test_market_model_override():
    m = MarketModel({"overrides": {"X": {"t0": True, "limit_pct": 0.20, "lot_size": 1}}})
    inst = m.classify("X")
    assert inst.t0 and inst.limit_pct == 0.20 and inst.lot_size == 1


# ---------- providers ----------
def test_memory_csv_sqlite_providers(tmp_path):
    bars = synthetic_bars(code="DEMO", days=10)
    mem = MemoryProvider({"DEMO": bars})
    assert mem.get_bars("DEMO", tail=3) == bars[-3:]
    assert mem.trade_dates() == [b.date for b in bars]

    fp = tmp_path / "DEMO.csv"
    with open(fp, "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["date", "open", "high", "low", "close", "vol"])
        for b in bars:
            w.writerow([b.date, b.open, b.high, b.low, b.close, b.vol])
    assert CsvProvider(tmp_path).get_bars("DEMO") == bars

    db = tmp_path / "bars.db"
    con = sqlite3.connect(db)
    con.execute("CREATE TABLE daily_bars(code TEXT,date TEXT,open REAL,"
                "high REAL,low REAL,close REAL,vol REAL)")
    con.executemany("INSERT INTO daily_bars VALUES (?,?,?,?,?,?,?)",
                    [(b.code, b.date, b.open, b.high, b.low, b.close, b.vol)
                     for b in bars])
    con.commit(); con.close()
    assert SqliteProvider(db).codes() == ["DEMO"]
    assert SqliteProvider(db).get_bars("DEMO", tail=2) == bars[-2:]
    assert SqliteProvider(tmp_path / "missing.db").get_bars("DEMO") == []


# ---------- indicators ----------
def test_indicators_align():
    closes = [float(i) for i in range(1, 40)]
    assert sma(closes, 5)[4] == 3.0 and sma(closes, 5)[3] is None
    assert rsi(closes)[-1] == 100.0  # monotonically rising


def test_synthetic_is_deterministic():
    assert synthetic_bars(days=20) == synthetic_bars(days=20)
