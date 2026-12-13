"""Minimal causal backtest engine.

Daily loop over the union of trade dates:
  1. execute yesterday's signals (T) at today's open — never same-bar;
  2. mark-to-market at today's close -> equity curve;
  3. call ``strategy.generate(bars[:T], ctx)`` for today's signals.

This "truncate before generate" discipline is the engine's core
guarantee: a strategy cannot see the future even if it tries.
Execution goes through the same RiskManager + PaperExecutor +
PaperAccount used for paper trading, so backtest and paper agree.
"""
from collections import defaultdict

from ..core.config import FrameworkConfig
from ..core.types import OrderIntent
from ..risk.manager import RiskManager
from ..trading.account import PaperAccount
from ..trading.executor import FeeModel, PaperExecutor
from ..trading.instruments import MarketModel
from .metrics import summarize


class BacktestResult:
    def __init__(self, account, equity_curve, trades, journal):
        self.account = account
        self.equity_curve = equity_curve  # [(date, asset)]
        self.trades = trades
        self.journal = journal
        self.metrics = summarize(equity_curve, trades)

    def __repr__(self):
        m = self.metrics
        return (f"<Backtest return={m['total_return']:.2%} "
                f"max_dd={m['max_drawdown']:.2%} trades={m['n_trades']}>")


class BacktestEngine:
    def __init__(self, cfg=None, market=None):
        self.cfg = cfg or FrameworkConfig()
        self.market = market or MarketModel()
        self.fees = FeeModel(self.cfg.commission_rate, self.cfg.commission_min,
                             self.cfg.stamp_tax_rate, self.cfg.transfer_fee_rate)

    def run(self, provider, strategy, codes=None):
        cfg = self.cfg
        codes = list(codes or provider.codes())
        bars_by_code = {}
        for c in codes:
            bars = [b for b in provider.get_bars(c)
                    if (not cfg.start or b.date >= cfg.start)
                    and (not cfg.end or b.date <= cfg.end)]
            if bars:
                bars_by_code[c] = bars
        if not bars_by_code:
            raise ValueError("no bars for any requested code")

        dates = sorted({b.date for bars in bars_by_code.values() for b in bars})
        by_code_date = {c: {b.date: b for b in bars}
                        for c, bars in bars_by_code.items()}

        account = PaperAccount(cash=cfg.capital, market=self.market)
        risk = RiskManager(
            account, market=self.market, max_positions=cfg.max_positions,
            max_position_pct=cfg.max_position_pct,
            min_order_amount=cfg.min_order_amount,
            min_order_pct=cfg.min_order_pct,
            check_price_limits=cfg.check_price_limits,
            fee_rate=cfg.commission_rate)
        executor = PaperExecutor(account, risk, fees=self.fees)

        pending = defaultdict(list)  # execution date -> [Signal]
        equity = []
        cursor = {c: 0 for c in bars_by_code}  # bars strictly before today

        last_prices = {}  # forward-filled closes for multi-calendar marking
        for today in dates:
            prices = {}
            for c, m in by_code_date.items():
                if today in m:
                    prices[c] = m[today].close
                    last_prices[c] = m[today].close
            # Markets trade on different calendars: a code with no bar
            # today keeps its last close instead of being marked at 0.
            prices = dict(last_prices)

            # 1) execute pending signals at today's open
            for sig in pending.pop(today, []):
                bar = by_code_date.get(sig.code, {}).get(today)
                if bar is None or not bar.open:
                    continue
                # prev close = last close strictly before today
                prior = [b for b in bars_by_code[sig.code] if b.date < today]
                prev = prior[-1].close if prior else None
                intent = OrderIntent(
                    code=sig.code, side=sig.action,
                    target_pct=sig.target_pct or cfg.order_pct,
                    reason=sig.reason, confidence=0.0)
                executor.execute(intent, today, bar.open,
                                 prev_close=prev, prices={**prices, sig.code: bar.open})

            # 2) equity at close
            equity.append((today, account.total_asset(prices)))

            # 3) advance cursors to include today, then generate signals
            snapshot = {}
            for c in codes:
                if c not in bars_by_code:
                    continue
                while (cursor[c] < len(bars_by_code[c])
                       and bars_by_code[c][cursor[c]].date <= today):
                    cursor[c] += 1
                snapshot[c] = bars_by_code[c][:cursor[c]]

            signals = strategy.generate(
                snapshot, {"date": today, "universe": codes}) or []
            for sig in signals:
                if str(sig.action).upper() not in ("BUY", "SELL"):
                    continue
                nxt = next((b.date for b in bars_by_code.get(sig.code, [])
                            if b.date > today), None)
                if nxt is not None:
                    pending[nxt].append(sig)

        return BacktestResult(account, equity, list(account.trades),
                              executor.journal)


def run_backtest(provider, strategy, cfg=None, codes=None, market=None):
    return BacktestEngine(cfg=cfg, market=market).run(provider, strategy, codes=codes)
