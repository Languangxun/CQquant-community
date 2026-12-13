"""External predictors (black-box probability providers).

Two adapters behind one result shape:

* ``PlatformPredictor`` — StockModel-style probability API
  (``POST /v1/predict`` etc.). Only probabilities + metadata cross
  the wire; no model internals are known or needed here.
* ``LocalCliPredictor`` — runs an operator-configured local CLI
  (e.g. a desktop prediction tool) per code and captures its report.
  The desktop code itself is never bundled into this repository.

Strategies consume predictors through a ``prob_provider(code, date)``
callable so backtests stay causal (see ``platform_prob_example``).
"""
from dataclasses import dataclass, field


@dataclass
class PredictionResult:
    code: str
    prob_up: float = None      # 0..1 when the source provides a probability
    score: float = None        # opaque source score, if any
    label: str = ""            # human-readable verdict from the source
    source: str = ""           # "platform" | "local_cli"
    ts: str = ""
    detail: dict = field(default_factory=dict)


from .local_cli import LocalCliError, LocalCliPredictor  # noqa: E402
from .platform import (DEFAULT_PLATFORM_BASE_URL, PlatformError,  # noqa: E402
                       PlatformPredictor)

__all__ = ["PredictionResult", "PlatformPredictor", "PlatformError",
           "LocalCliPredictor", "LocalCliError", "DEFAULT_PLATFORM_BASE_URL"]
