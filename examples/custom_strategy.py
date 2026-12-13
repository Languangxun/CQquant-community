"""Template: copy this file, rename, implement generate().

Rules that keep a strategy honest inside this framework:
  * only use bars passed in (they end at day T) — no file/network I/O
    for prices inside generate(); data belongs in a DataProvider;
  * emit Signal(action="BUY"/"SELL"); sizing caps are enforced by the
    RiskManager, not by you (target_pct is a request, not a promise);
  * explain yourself in ``reason`` — it lands in the trade journal.
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from aiquant.core.strategy import BaseStrategy, register
from aiquant.core.types import Signal
from aiquant.factors.technical import rsi, sma


@register
class MyStrategy(BaseStrategy):
    name = "my_strategy"
    description = "TODO: describe the hypothesis in one line"

    def generate(self, bars_by_code, ctx=None):
        date = (ctx or {}).get("date", "")
        out = []
        for code, bars in (bars_by_code or {}).items():
            if len(bars) < 21:
                continue
            closes = [b.close for b in bars]
            ma20 = sma(closes, 20)[-1]
            r14 = rsi(closes)[-1]
            if ma20 is None or r14 is None:
                continue
            if closes[-1] > ma20 and r14 < 70:
                out.append(Signal(code=code, action="BUY", score=60.0,
                                  reason="close>MA20 and RSI<70",
                                  signal_date=date or bars[-1].date,
                                  target_pct=20.0))
            elif closes[-1] < ma20:
                out.append(Signal(code=code, action="SELL", score=60.0,
                                  reason="close<MA20",
                                  signal_date=date or bars[-1].date))
        return out


if __name__ == "__main__":
    from aiquant.backtest import run_backtest
    from aiquant.data.synthetic import synthetic_provider

    print(run_backtest(synthetic_provider(seed=7), MyStrategy()))
