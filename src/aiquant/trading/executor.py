"""Paper executor: applies a RiskManager decision and settles fees.

Fee model (all fractions, configurable): commission with a per-order
minimum, stamp tax on sells (if the instrument levies it), and a
transfer fee when the instrument says so. This class is the only
place that turns a validated decision into account mutations and
``Trade`` records; a real-broker adapter would sit behind the same
risk gate (see ``aiquant.broker.Broker``).
"""
from ..core.types import Trade
from ..trading.orders import FILLED, REQUESTED, VALIDATED, OrderJournal


class FeeModel:
    def __init__(self, commission_rate=0.00025, commission_min=5.0,
                 stamp_tax_rate=0.0005, transfer_fee_rate=0.00001):
        self.commission_rate = float(commission_rate)
        self.commission_min = float(commission_min)
        self.stamp_tax_rate = float(stamp_tax_rate)
        self.transfer_fee_rate = float(transfer_fee_rate)

    def fee_for(self, side, amount, instrument):
        fee = max(amount * self.commission_rate, self.commission_min) \
            if amount > 0 else 0.0
        if side == "SELL" and getattr(instrument, "stamp_tax", False):
            fee += amount * self.stamp_tax_rate
        if getattr(instrument, "transfer_fee", False):
            fee += amount * self.transfer_fee_rate
        return round(fee, 2)


class PaperExecutor:
    def __init__(self, account, risk, fees=None, journal=None):
        self.account = account
        self.risk = risk
        self.fees = fees or FeeModel()
        self.journal = journal or OrderJournal()

    def execute(self, intent, date, price, prev_close=None, prices=None):
        """Run one intent through risk -> fill. Returns Trade or None."""
        side = str(intent.side).upper()
        self.journal.add(code=intent.code, action=side, status=REQUESTED,
                         reason=intent.reason, date=date)
        if side == "BUY":
            d = self.risk.check_buy(
                intent.code, price, date, amount=intent.amount or None,
                target_pct=intent.target_pct or None, prices=prices,
                prev_close=prev_close)
        elif side == "SELL":
            d = self.risk.check_sell(intent.code, price, date,
                                     prev_close=prev_close)
        else:
            return None
        self.journal.add(code=intent.code, action=side, status=d.status,
                         reason=d.reason, date=date, shares=d.shares)
        if not d.allowed:
            return None
        fee = self.fees.fee_for(side, d.amount, d.instrument)
        if side == "BUY":
            if d.amount + fee > self.account.cash + 1e-9:
                return None
            self.account.apply_buy(intent.code, date, d.shares, price, fee)
            pnl = 0.0
        else:
            pnl = self.account.apply_sell(intent.code, date, d.shares,
                                          price, fee)
        trade = Trade(code=intent.code, date=date, side=side, price=price,
                      shares=d.shares, amount=round(d.amount, 2), fee=fee,
                      reason=intent.reason or d.reason, realized_pnl=round(pnl, 2))
        self.account.trades.append(trade)
        self.journal.add(code=intent.code, action=side, status=FILLED,
                         date=date, shares=d.shares, price=price, fee=fee)
        return trade
