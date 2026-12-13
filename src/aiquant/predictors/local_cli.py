"""Local desktop-predictor CLI adapter (operator-configured, no bundling).

The desktop prediction tool is *not* part of this repository. If you
have it locally, point the SYS settings command template at it, e.g.::

    python3 /path/to/your_predict.py {code}

The adapter runs it without a shell (``shell=False``), captures the
report text, and extracts a JSON object from stdout when present.
Trust boundary: the command is whatever the local operator configured
in their own settings file — this endpoint is for a local deployment.
"""
import re
import shlex
import subprocess

from . import PredictionResult

_CODE_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._\-/:]{0,39}$")
_MAX_TEXT = 4000


class LocalCliError(RuntimeError):
    pass


def _default_runner(argv, timeout):
    return subprocess.run(argv, capture_output=True, text=True,
                          timeout=timeout, shell=False)


class LocalCliPredictor:
    name = "local_cli"
    source = "local_cli"

    def __init__(self, command_template, timeout=60, runner=None):
        tmpl = str(command_template or "").strip()
        if "{code}" not in tmpl:
            raise LocalCliError(
                "command template must contain {code}, e.g. "
                "'python3 /path/predict.py {code}'")
        self.template = tmpl
        self.timeout = float(timeout)
        self._run = runner or _default_runner

    def argv_for(self, code):
        code = str(code or "").strip()
        if not _CODE_RE.match(code) or ".." in code:
            raise LocalCliError(f"invalid code: {code!r}")
        argv = [tok.replace("{code}", code) for tok in shlex.split(self.template)]
        if not argv:
            raise LocalCliError("empty command template")
        return argv

    def predict(self, code):
        argv = self.argv_for(code)
        try:
            proc = self._run(argv, self.timeout)
        except subprocess.TimeoutExpired as e:
            raise LocalCliError(f"local predict timed out after {self.timeout:g}s") from e
        except OSError as e:
            raise LocalCliError(f"cannot run local predictor {argv[0]!r}: {e}") from e
        out = (getattr(proc, "stdout", "") or "").strip()
        err = (getattr(proc, "stderr", "") or "").strip()
        if getattr(proc, "returncode", 0) != 0:
            raise LocalCliError(
                f"local predictor exited {proc.returncode}: {(err or out)[:500]}")
        parsed = _extract_json(out)
        prob = None
        if isinstance(parsed, dict):
            for key in ("prob_up", "probability", "prob"):
                if isinstance(parsed.get(key), (int, float)):
                    prob = float(parsed[key])
                    break
        return PredictionResult(
            code=str(code), prob_up=prob, label="local_cli",
            source=self.source,
            detail={"text": out[:_MAX_TEXT], "json": parsed,
                    "command": argv[0]})


def _extract_json(text):
    import json
    try:
        return json.loads(text)
    except (ValueError, TypeError):
        pass
    m = re.search(r"\{.*\}", text or "", flags=re.S)
    if m:
        try:
            return json.loads(m.group(0))
        except ValueError:
            return None
    return None
