"""Core value types. Standard library only, immutable where it makes sense."""
from dataclasses import dataclass, field


@dataclass(frozen=True)
class Bar:
    """One OHLCV bar. ``date`` is ``YYYY-MM-DD`` (daily framework)."""
    code: str
    date: str
    open: float = 0.0
    high: float = 0.0
    low: float = 0.0
    close: float = 0.0
    vol: float = 0.0


@dataclass(frozen=True)
class Signal:
    """Strategy output on day T (close). Executed no earlier than T+1.

    ``target_pct`` is the intended position size as % of total assets;
    0 means "use the engine/risk default". ``score`` is opaque to the
    framework (ranking only).
    """
    code: str
    action: str  # BUY / SELL
    score: float = 0.0
    reason: str = ""
    signal_date: str = ""
    name: str = ""
    target_pct: float = 0.0


@dataclass(frozen=True)
class OrderIntent:
    """Decision-layer intent handed to risk/execution (no fill details)."""
    code: str
    side: str  # BUY / SELL
    target_pct: float = 0.0
    amount: float = 0.0
    reason: str = ""
    confidence: float = 0.0


@dataclass(frozen=True)
class Trade:
    code: str
    date: str
    side: str  # BUY / SELL
    price: float = 0.0
    shares: float = 0.0
    amount: float = 0.0
    fee: float = 0.0
    reason: str = ""
    realized_pnl: float = 0.0  # SELL only; 0 for BUY


@dataclass
class Position:
    code: str
    shares: float = 0.0
    cost: float = 0.0  # average cost
    price: float = 0.0
    meta: dict = field(default_factory=dict)
