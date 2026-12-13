"""Deterministic synthetic bars for demos/tests.

Not market data: a seeded random walk with mild trends/regimes so the
example strategy has something to react to. Same seed => same bars,
which keeps tests and CI reproducible.
"""
import math
import random
from datetime import date, timedelta

from ..core.types import Bar
from .provider import MemoryProvider


def business_days(start="2024-01-02", count=250):
    y, m, d = (int(x) for x in start.split("-"))
    cur = date(y, m, d)
    out = []
    while len(out) < count:
        if cur.weekday() < 5:
            out.append(cur.isoformat())
        cur += timedelta(days=1)
    return out


def synthetic_bars(code="sh600519", seed=42, days=250, start_price=100.0,
                    start="2024-01-02", drift=0.0005, vol=0.015):
    rng = random.Random(seed)
    dates = business_days(start, days)
    price = float(start_price)
    bars = []
    for i, dt in enumerate(dates):
        regime = drift * (1.0 + math.sin(i / 37.0))
        open_ = price
        close = max(0.01, price * (1.0 + regime + rng.gauss(0, vol)))
        high = max(open_, close) * (1.0 + abs(rng.gauss(0, vol * 0.4)))
        low = min(open_, close) * (1.0 - abs(rng.gauss(0, vol * 0.4)))
        bars.append(Bar(code=code, date=dt, open=open_, high=high, low=low,
                        close=close, vol=float(rng.randint(1_000, 100_000))))
        price = close
    return bars


def synthetic_provider(codes=("sh600519",), seed=42, **kw):
    prov = MemoryProvider()
    for i, code in enumerate(codes):
        prov.add(code, synthetic_bars(code=code, seed=seed + i, **kw))
    return prov
