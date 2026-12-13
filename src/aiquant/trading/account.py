"""Paper account: cash + lots with T+1/T+0 availability.

Lots are FIFO ``[buy_date, shares, price]`` per code. ``available_shares``
implements settlement: a T+1 instrument bought today cannot be sold
today; a T+0 instrument can. The account knows nothing about signals,
risk policy or fees — the executor settles those.
"""
from .instruments import MarketModel


class PaperAccount:
    def __init__(self, cash=100_000.0, market=None):
        self.cash = float(cash)
        self.market = market or MarketModel()
        self.lots = {}        # code -> list[[date, shares, price]]
        self.trades = []      # list[Trade]
        self.realized_pnl = 0.0

    # ---------- queries ----------
    def position_codes(self):
        return [c for c, lots in self.lots.items() if sum(l[1] for l in lots) > 0]

    def shares_of(self, code):
        return sum(l[1] for l in self.lots.get(code, []))

    def position_value(self, code, price):
        return self.shares_of(code) * float(price or 0.0)

    def total_asset(self, prices):
        return self.cash + sum(
            self.position_value(c, (prices or {}).get(c, 0.0))
            for c in self.position_codes())

    def available_shares(self, code, on_date):
        inst = self.market.classify(code)
        total = 0.0
        for buy_date, shares, _px in self.lots.get(code, []):
            if inst.t0 or buy_date < on_date:
                total += shares
        return total

    def max_buy_shares(self, price, fee_rate=0.0):
        if not price or price <= 0:
            return 0.0
        return int(self.cash / (price * (1.0 + float(fee_rate or 0.0))))

    def snapshot(self, prices=None):
        prices = prices or {}
        return {
            "cash": round(self.cash, 2),
            "positions": {
                c: {"shares": self.shares_of(c),
                    "price": prices.get(c, 0.0),
                    "value": round(self.position_value(c, prices.get(c, 0.0)), 2)}
                for c in self.position_codes()},
            "asset": round(self.total_asset(prices), 2),
            "realized_pnl": round(self.realized_pnl, 2),
        }

    # ---------- mutations (called by the executor after risk approval) ----------
    def apply_buy(self, code, date, shares, price, fee=0.0):
        self.cash -= shares * price + fee
        self.lots.setdefault(code, []).append([date, float(shares), float(price)])

    def apply_sell(self, code, date, shares, price, fee=0.0):
        """FIFO-consume lots; returns realized P&L (proceeds - fees - cost)."""
        remaining = float(shares)
        cost = 0.0
        lots = self.lots.get(code, [])
        # Consume only lots sellable on ``date`` first, oldest first.
        inst = self.market.classify(code)
        order = sorted(range(len(lots)),
                       key=lambda i: (0 if (inst.t0 or lots[i][0] < date) else 1,
                                      lots[i][0]))
        for i in order:
            if remaining <= 0:
                break
            if not (inst.t0 or lots[i][0] < date):
                continue
            take = min(remaining, lots[i][1])
            cost += take * lots[i][2]
            lots[i][1] -= take
            remaining -= take
        held = remaining  # unsellable remainder (caller/risk prevents this)
        sold = float(shares) - held
        pnl = sold * price - fee - cost
        self.cash += sold * price - fee
        self.realized_pnl += pnl
        self.lots[code] = [l for l in lots if l[1] > 1e-12]
        return pnl
