"""Strategy base class + registry.

Contract (the whole framework hinges on it):

    generate(bars_by_code, ctx) -> list[Signal]

* ``bars_by_code``: ``{code: [Bar, ...]}`` ascending by date, truncated
  at day T. A strategy must never assume bars after T exist.
* ``ctx``: plain dict, e.g. ``{"date": "2024-06-03", "universe": [...]}``.
  Convention only; strategies ignore keys they do not need.
* Signals carry ``signal_date == T`` by convention and are executed by
  the engine on the next bar for that code (default T+1 open).
"""
from .types import Signal  # noqa: F401  (re-exported for strategy authors)


class BaseStrategy:
    name = "base"
    description = ""

    def generate(self, bars_by_code, ctx=None):
        raise NotImplementedError

    def __repr__(self):
        return f"<Strategy {self.name}>"


class StrategyRegistry:
    def __init__(self):
        self._items = {}

    def register(self, strat_or_cls):
        inst = strat_or_cls() if isinstance(strat_or_cls, type) else strat_or_cls
        self._items[inst.name] = inst
        return inst

    def get(self, name):
        return self._items.get(name)

    def list(self):
        return sorted(self._items.values(), key=lambda s: s.name)

    def names(self):
        return sorted(self._items)

    def clear(self):
        self._items.clear()


registry = StrategyRegistry()


def register(cls):
    """Decorator: ``@register class MyStrat(BaseStrategy): ...``

    Registers an instance in the global registry but returns the class
    itself, so the decorated name stays callable/instantiable.
    """
    registry.register(cls)
    return cls
