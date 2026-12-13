"""Pre-trade risk: the independent gate between decision and execution.

Checks (all deterministic, all unit-testable without any market data):
max number of positions, max single-position weight, minimum order
size (small-account adaptive: ``min(min_amount, asset*min_pct%)``),
board-lot rounding, cash sufficiency, sellable shares (T+1/T+0 via
:class:`~aiquant.trading.instruments.MarketModel`), and optional
daily price-limit blocking.
"""
from dataclasses import dataclass

from ..trading.instruments import MarketModel
from ..trading.orders import NO_CHANGE, REJECTED, VALIDATED


@dataclass
class RiskDecision:
    allowed: bool
    status: str           # VALIDATED / REJECTED / NO_CHANGE
    reason: str = ""
    shares: float = 0.0
    amount: float = 0.0    # shares * price (before fees)
    instrument: object = None

    def __bool__(self):
        return self.allowed


class RiskManager:
    def __init__(self, account, market=None, max_positions=5,
                 max_position_pct=20.0, min_order_amount=5_000.0,
                 min_order_pct=5.0, check_price_limits=True,
                 fee_rate=0.0):
        self.account = account
        self.market = market or MarketModel()
        self.max_positions = int(max_positions)
        self.max_position_pct = float(max_position_pct)
        self.min_order_amount = float(min_order_amount)
        self.min_order_pct = float(min_order_pct)
        self.check_price_limits = check_price_limits
        self.fee_rate = float(fee_rate or 0.0)

    def min_amount_for(self, total_asset):
        return min(self.min_order_amount,
                   float(total_asset) * self.min_order_pct / 100.0)

    def _limit_blocked(self, inst, side, price, prev_close):
        if not self.check_price_limits or not prev_close or prev_close <= 0:
            return False
        lim = float(getattr(inst, "limit_pct", 0.10) or 0.10)
        if lim >= 0.99:
            return False
        chg = price / prev_close - 1.0
        return ((side == "BUY" and chg >= lim - 0.002) or
                (side == "SELL" and chg <= -lim + 0.002))

    # ---------- BUY ----------
    def check_buy(self, code, price, trade_date, amount=None,
                  target_pct=None, prices=None, prev_close=None, name=""):
        inst = self.market.classify(code, name)
        if not price or price <= 0:
            return RiskDecision(False, NO_CHANGE, "no price", instrument=inst)
        held = self.account.shares_of(code) if hasattr(self.account, "shares_of") else 0
        if held <= 0 and len(self.account.position_codes()) >= self.max_positions:
            return RiskDecision(False, REJECTED, "max positions reached",
                                instrument=inst)
        if self._limit_blocked(inst, "BUY", price, prev_close):
            return RiskDecision(False, REJECTED, "at/above price limit",
                                instrument=inst)

        prices = prices or {code: price}
        total = self.account.total_asset(prices)
        if amount is None:
            amount = (total * float(target_pct or 0.0) / 100.0
                      - self.account.position_value(code, price))
        cap_room = total * self.max_position_pct / 100.0 \
            - self.account.position_value(code, price)
        amount = min(float(amount), cap_room)
        if amount < self.min_amount_for(total):
            return RiskDecision(False, NO_CHANGE, "below minimum order",
                                instrument=inst)

        lot = inst.lot_size
        if not lot or lot <= 0:  # fractional instrument
            shares = round(amount / price, 6)
            if shares <= 0 or shares * price * (1 + self.fee_rate) > self.account.cash:
                return RiskDecision(False, NO_CHANGE, "insufficient cash",
                                    instrument=inst)
            return RiskDecision(True, VALIDATED, shares=shares,
                                amount=shares * price, instrument=inst)

        shares = int(amount / price)
        shares -= shares % int(lot)
        if shares <= 0 and price * lot <= cap_room + 1e-9:
            shares = int(lot)  # small account: one board lot if it fits the cap
        rate = self.fee_rate + (0.00001 if inst.transfer_fee else 0.0)
        shares = min(shares, int(self.account.max_buy_shares(price, rate)))
        if lot and lot > 0:
            shares -= shares % int(lot)
        if shares <= 0:
            return RiskDecision(False, NO_CHANGE, "insufficient cash",
                                instrument=inst)
        return RiskDecision(True, VALIDATED, shares=float(shares),
                            amount=shares * price, instrument=inst)

    # ---------- SELL ----------
    def check_sell(self, code, price, trade_date, shares=None,
                   prev_close=None, name=""):
        inst = self.market.classify(code, name)
        if not price or price <= 0:
            return RiskDecision(False, NO_CHANGE, "no price", instrument=inst)
        avail = self.account.available_shares(code, trade_date)
        if avail <= 0:
            return RiskDecision(False, NO_CHANGE, "no sellable shares",
                                instrument=inst)
        if self._limit_blocked(inst, "SELL", price, prev_close):
            return RiskDecision(False, REJECTED, "at/below price limit",
                                instrument=inst)
        shares = float(avail if shares is None else min(shares, avail))
        if inst.lot_size and inst.lot_size > 0 and shares < avail:
            shares = float(int(shares) - int(shares) % int(inst.lot_size))
        if shares <= 0:
            return RiskDecision(False, NO_CHANGE, "no sellable shares",
                                instrument=inst)
        return RiskDecision(True, VALIDATED, shares=shares,
                            amount=shares * price, instrument=inst)
