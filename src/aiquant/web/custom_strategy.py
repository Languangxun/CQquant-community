"""Web-pasted custom strategies: AST validation + restricted execution.

Code pasted in the settings page is *never* imported to disk. It is
parsed, rejected if it uses imports / dunder access / eval-family
names, then executed in a namespace exposing only this framework's
``BaseStrategy``/``Signal`` and the textbook indicators, with a small
safe-builtins subset. This is a local demo tool for the operator's own
deployment — never expose an instance that runs untrusted code to a
public network without your own sandboxing/host isolation.
"""
import ast

from ..core.strategy import BaseStrategy
from ..core.types import Signal
from ..factors.technical import atr, ema, returns, rsi, sma

_FORBIDDEN_NAMES = {"eval", "exec", "compile", "open", "__import__", "input",
                    "globals", "locals", "getattr", "setattr", "delattr",
                    "vars", "dir", "breakpoint", "help"}
_FORBIDDEN_NODES = (ast.Import, ast.ImportFrom, ast.Global, ast.Nonlocal,
                    ast.AsyncFunctionDef, ast.AsyncFor, ast.AsyncWith,
                    ast.Yield, ast.YieldFrom, ast.Await)

_SAFE_BUILTINS = {
    "__build_class__": __build_class__,
    "abs": abs, "min": min, "max": max, "sum": sum, "len": len,
    "range": range, "enumerate": enumerate, "zip": zip, "sorted": sorted,
    "reversed": reversed, "float": float, "int": int, "bool": bool,
    "str": str, "list": list, "dict": dict, "set": set, "tuple": tuple,
    "round": round, "isinstance": isinstance, "print": lambda *a, **k: None,
}


class CustomStrategyError(ValueError):
    pass


def validate_source(code):
    """Parse + AST policy check. Returns the ast.Module."""
    if not str(code or "").strip():
        raise CustomStrategyError("code is empty")
    if len(code) > 20000:
        raise CustomStrategyError("code exceeds 20000 chars")
    try:
        tree = ast.parse(code)
    except SyntaxError as e:
        raise CustomStrategyError(f"syntax error: {e}") from e
    for node in ast.walk(tree):
        if isinstance(node, _FORBIDDEN_NODES):
            raise CustomStrategyError(
                f"forbidden construct: {type(node).__name__} (no imports/async)")
        if isinstance(node, ast.Name) and node.id in _FORBIDDEN_NAMES:
            raise CustomStrategyError(f"forbidden name: {node.id}")
        if isinstance(node, ast.Attribute) and node.attr.startswith("_"):
            raise CustomStrategyError(f"forbidden attribute: {node.attr}")
        if isinstance(node, ast.Constant) and isinstance(node.value, str) \
                and "__" in node.value and "class" in node.value:
            raise CustomStrategyError("forbidden string literal")
    return tree


def build_custom_strategy(code, class_name=None):
    """Validate and instantiate the pasted strategy class."""
    validate_source(code)
    ns = {
        "__name__": "web_strategy",
        "__builtins__": dict(_SAFE_BUILTINS),
        "BaseStrategy": BaseStrategy,
        "Signal": Signal,
        "sma": sma, "ema": ema, "rsi": rsi, "atr": atr, "returns": returns,
    }
    try:
        exec(compile(code, "<web-strategy>", "exec"), ns)  # noqa: S102 - restricted above
    except Exception as e:
        raise CustomStrategyError(f"execution failed: {type(e).__name__}: {e}") from e
    candidates = []
    for name, obj in ns.items():
        if isinstance(obj, type) and issubclass(obj, BaseStrategy) \
                and obj is not BaseStrategy:
            candidates.append((name, obj))
    if class_name:
        candidates = [(n, o) for n, o in candidates if n == class_name] or candidates
    if not candidates:
        raise CustomStrategyError(
            "no BaseStrategy subclass found in pasted code")
    cls = candidates[0][1]
    try:
        return cls()
    except Exception as e:
        raise CustomStrategyError(
            f"strategy constructor needs no required args: {e}") from e
