"""Config loading (TOML via stdlib ``tomllib``, Python >= 3.11;
falls back to a minimal ``tomli`` import if present).

The framework ships defaults in code; a config file only overrides.
No secrets belong in config files committed to git — see
``config.example.toml`` and ``SECURITY.md``.
"""
from dataclasses import dataclass, field


@dataclass
class FrameworkConfig:
    capital: float = 100_000.0
    start: str = ""          # YYYY-MM-DD, empty = from first bar
    end: str = ""
    order_pct: float = 20.0  # default BUY target, % of total assets
    # fees (fractions, not percent)
    commission_rate: float = 0.00025
    commission_min: float = 5.0
    stamp_tax_rate: float = 0.0005   # SELL only, if instrument.stamp_tax
    transfer_fee_rate: float = 0.00001
    # risk
    max_positions: int = 5
    max_position_pct: float = 20.0
    min_order_amount: float = 5_000.0
    min_order_pct: float = 5.0
    check_price_limits: bool = True
    extra: dict = field(default_factory=dict)

    @classmethod
    def from_dict(cls, data):
        data = data or {}
        known = {f for f in cls.__dataclass_fields__ if f != "extra"}
        kw = {k: v for k, v in data.items() if k in known}
        cfg = cls(**kw)
        cfg.extra = {k: v for k, v in data.items() if k not in known}
        return cfg


def load_config(path=None):
    """Load ``path`` (TOML) into a FrameworkConfig; defaults if None/missing."""
    if not path:
        return FrameworkConfig()
    try:
        import tomllib
    except ModuleNotFoundError:  # pragma: no cover - py<3.11 with tomli
        import tomli as tomllib  # type: ignore
    with open(path, "rb") as f:
        return FrameworkConfig.from_dict(tomllib.load(f))
