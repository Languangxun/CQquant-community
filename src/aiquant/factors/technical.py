"""Textbook technical indicators, pure Python, no numpy dependency.

Each returns a list aligned with the input closes (``None`` where the
window is not yet full). These are *building blocks*, not strategies:
community members are expected to compose or replace them.
"""


def sma(values, window):
    out = []
    for i in range(len(values)):
        if i + 1 < window:
            out.append(None)
        else:
            out.append(sum(values[i + 1 - window:i + 1]) / window)
    return out


def ema(values, span):
    if not values:
        return []
    k = 2.0 / (span + 1.0)
    out = [float(values[0])]
    for v in values[1:]:
        out.append(v * k + out[-1] * (1 - k))
    return out


def rsi(closes, window=14):
    """Wilder's RSI; ``None`` until ``window`` returns are available."""
    out = [None] * len(closes)
    if len(closes) <= window:
        return out
    gains = losses = 0.0
    for i in range(1, window + 1):
        d = closes[i] - closes[i - 1]
        gains += max(d, 0.0)
        losses += max(-d, 0.0)
    gains /= window
    losses /= window
    out[window] = 100.0 if losses == 0 else 100.0 - 100.0 / (1.0 + gains / losses)
    for i in range(window + 1, len(closes)):
        d = closes[i] - closes[i - 1]
        gains = (gains * (window - 1) + max(d, 0.0)) / window
        losses = (losses * (window - 1) + max(-d, 0.0)) / window
        out[i] = 100.0 if losses == 0 else 100.0 - 100.0 / (1.0 + gains / losses)
    return out


def atr(bars, window=14):
    """Average true range from Bar-like objects (``high/low/close``)."""
    out = [None] * len(bars)
    if len(bars) < 2:
        return out
    trs = []
    for i, b in enumerate(bars):
        if i == 0:
            trs.append(b.high - b.low)
        else:
            pc = bars[i - 1].close
            trs.append(max(b.high - b.low, abs(b.high - pc), abs(b.low - pc)))
    if len(trs) < window:
        return out
    out[window - 1] = sum(trs[:window]) / window
    for i in range(window, len(trs)):
        out[i] = (out[i - 1] * (window - 1) + trs[i]) / window
    return out


def returns(closes):
    return [None] + [
        (closes[i] / closes[i - 1] - 1.0) if closes[i - 1] else 0.0
        for i in range(1, len(closes))
    ]
