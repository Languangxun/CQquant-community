"""Example strategy — a teaching demo, NOT a trading recommendation.

Dual moving averages: BUY when the fast SMA crosses above the slow
SMA, SELL on the opposite cross. It exists so newcomers can see the
``generate()`` contract end-to-end and replace it with their own work.
Past/demo performance says nothing about future results.
"""
from ..core.strategy import BaseStrategy, register
from ..core.types import Signal
from ..factors.technical import sma


@register
class MaCrossExample(BaseStrategy):
    name = "ma_cross_example"
    description = "Demo only: fast/slow SMA crossover (replace me)"

    def __init__(self, fast=5, slow=20, target_pct=20.0):
        self.fast = int(fast)
        self.slow = int(slow)
        self.target_pct = float(target_pct)

    def generate(self, bars_by_code, ctx=None):
        date = (ctx or {}).get("date", "")
        out = []
        for code, bars in (bars_by_code or {}).items():
            if len(bars) < self.slow + 1:
                continue
            closes = [b.close for b in bars]
            f, s = sma(closes, self.fast), sma(closes, self.slow)
            if f[-2] is None or s[-2] is None or f[-1] is None or s[-1] is None:
                continue
            when = date or bars[-1].date
            if f[-2] <= s[-2] and f[-1] > s[-1]:
                out.append(Signal(code=code, action="BUY", score=50.0,
                                  reason=f"MA{self.fast} crossed above MA{self.slow}",
                                  signal_date=when, target_pct=self.target_pct))
            elif f[-2] >= s[-2] and f[-1] < s[-1]:
                out.append(Signal(code=code, action="SELL", score=50.0,
                                  reason=f"MA{self.fast} crossed below MA{self.slow}",
                                  signal_date=when))
        out.sort(key=lambda s: -s.score)
        return out


@register
class PlatformProbExample(BaseStrategy):
    """Demo: trade an external probability provider's ``prob_up``.

    Causality contract: ``prob_provider(code, signal_date)`` must only
    return probabilities known at that date. The web backtest passes no
    provider (the live API only knows *current* probabilities), so this
    strategy stays silent in historical backtests unless the caller
    injects a historical prob series — never the current snapshot.
    """
    name = "platform_prob_example"
    description = ("External prob_up threshold (needs injected historical "
                   "probabilities; silent in plain backtest)")

    def __init__(self, threshold=0.55, sell_below=0.45, target_pct=20.0,
                 prob_provider=None):
        self.threshold = float(threshold)
        self.sell_below = float(sell_below)
        self.target_pct = float(target_pct)
        self.prob_provider = prob_provider

    def generate(self, bars_by_code, ctx=None):
        if self.prob_provider is None:
            return []
        date = (ctx or {}).get("date", "")
        out = []
        for code, bars in (bars_by_code or {}).items():
            if not bars:
                continue
            when = date or bars[-1].date
            try:
                prob = self.prob_provider(code, when)
            except Exception:
                prob = None
            if prob is None:
                continue
            prob = float(prob)
            if prob >= self.threshold:
                out.append(Signal(code=code, action="BUY",
                                  score=round(prob * 100, 1),
                                  reason=f"prob_up={prob:.4f}>={self.threshold}",
                                  signal_date=when, target_pct=self.target_pct))
            elif prob <= self.sell_below:
                out.append(Signal(code=code, action="SELL",
                                  score=round(prob * 100, 1),
                                  reason=f"prob_up={prob:.4f}<={self.sell_below}",
                                  signal_date=when))
        out.sort(key=lambda s: -s.score)
        return out


@register
class MomentumBreakoutExample(BaseStrategy):
    """Demo only: BUY when close breaks the prior N-day high on volume."""
    name = "momentum_breakout_example"
    description = "Demo only: N-day high breakout with volume confirmation"

    def __init__(self, window=20, vol_mult=1.2, target_pct=20.0):
        self.window = int(window)
        self.vol_mult = float(vol_mult)
        self.target_pct = float(target_pct)

    def generate(self, bars_by_code, ctx=None):
        date = (ctx or {}).get("date", "")
        out = []
        for code, bars in (bars_by_code or {}).items():
            n = self.window
            if len(bars) < n + 1:
                continue
            closes = [b.close for b in bars]
            vols = [b.vol for b in bars]
            hi = max(closes[-n - 1:-1])
            vavg = sum(vols[-n:]) / n if n else 0.0
            if closes[-1] > hi and (not vavg or vols[-1] >= vavg * self.vol_mult):
                out.append(Signal(code=code, action="BUY", score=55.0,
                                  reason=f"breakout > prior {n}D high {hi:.2f}",
                                  signal_date=date or bars[-1].date,
                                  target_pct=self.target_pct))
            elif closes[-1] < hi * 0.97:
                out.append(Signal(code=code, action="SELL", score=55.0,
                                  reason="lost breakout zone",
                                  signal_date=date or bars[-1].date))
        out.sort(key=lambda s: -s.score)
        return out


@register
class RsiMeanReversionExample(BaseStrategy):
    """Demo only: BUY oversold RSI below a moving average, SELL overbought."""
    name = "rsi_mean_reversion_example"
    description = "Demo only: RSI oversold buy / overbought sell"

    def __init__(self, window=14, buy_below=30.0, sell_above=70.0,
                 ma_window=20, target_pct=20.0):
        self.window = int(window)
        self.buy_below = float(buy_below)
        self.sell_above = float(sell_above)
        self.ma_window = int(ma_window)
        self.target_pct = float(target_pct)

    def generate(self, bars_by_code, ctx=None):
        from ..factors.technical import rsi
        date = (ctx or {}).get("date", "")
        need = max(self.window + 1, self.ma_window)
        out = []
        for code, bars in (bars_by_code or {}).items():
            if len(bars) < need:
                continue
            closes = [b.close for b in bars]
            r = rsi(closes, self.window)[-1]
            ma = sma(closes, self.ma_window)[-1]
            if r is None or ma is None:
                continue
            when = date or bars[-1].date
            if r < self.buy_below and closes[-1] < ma:
                out.append(Signal(code=code, action="BUY", score=50.0,
                                  reason=f"RSI{self.window}={r:.1f} oversold",
                                  signal_date=when, target_pct=self.target_pct))
            elif r > self.sell_above:
                out.append(Signal(code=code, action="SELL", score=50.0,
                                  reason=f"RSI{self.window}={r:.1f} overbought",
                                  signal_date=when))
        out.sort(key=lambda s: -s.score)
        return out
