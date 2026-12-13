"""Market rules (``MarketModel``): how an instrument may trade.

Generic and configurable on purpose — no single exchange's rulebook is
baked in as truth. A ``classify()`` result depends only on
``(code, name, cfg)``:

    kind:       free-form label, e.g. "stock" / "etf" / "crypto" / "fut"
    t0:         True = buyable and sellable the same day; False = T+1
    limit_pct:  daily price-limit fraction (0.10 = ±10%); >=0.99 = none
    stamp_tax / transfer_fee: which fee components apply
    lot_size:   board lot (100 for CN-style equities, 1 for US, 0 = fractional)

Override per code via cfg::

    {"overrides": {"MYCODE": {"t0": True, "limit_pct": 0.20, "lot_size": 1}}}
"""
from dataclasses import dataclass


@dataclass(frozen=True)
class Instrument:
    code: str
    name: str = ""
    kind: str = "stock"
    t0: bool = False
    limit_pct: float = 0.10
    stamp_tax: bool = True
    transfer_fee: bool = True
    lot_size: int = 100

    @property
    def t_plus_1(self):
        return not self.t0

    def to_dict(self):
        return {k: getattr(self, k) for k in
                ("code", "name", "kind", "t0", "limit_pct",
                 "stamp_tax", "transfer_fee", "lot_size")}


class MarketModel:
    def __init__(self, cfg=None):
        cfg = cfg if isinstance(cfg, dict) else {}
        self.defaults = dict(cfg.get("defaults") or {})
        self.overrides = {
            str(k).lower(): dict(v or {})
            for k, v in (cfg.get("overrides") or {}).items()}
        self.prefix_kinds = {
            str(k).lower(): dict(v or {})
            for k, v in (cfg.get("prefix_kinds") or {}).items()}

    def classify(self, code, name=""):
        code_l = str(code or "").lower()
        kw = {"code": str(code or ""), "name": str(name or "")}
        # longest matching prefix wins, e.g. "crypto:" / "us:"
        best = ""
        for prefix, rules in self.prefix_kinds.items():
            if code_l.startswith(prefix) and len(prefix) > len(best):
                best, kw = prefix, {**kw, **rules}
        if not best:
            kw.update(self.defaults)
        kw.update(self.overrides.get(code_l, {}))
        known = {f for f in Instrument.__dataclass_fields__}
        return Instrument(**{k: v for k, v in kw.items() if k in known})


_DEFAULT = MarketModel()


def classify(code, name=""):
    return _DEFAULT.classify(code, name)
