"""Order lifecycle journal: REQUESTED -> VALIDATED -> FILLED,
with REJECTED / NO_CHANGE / HOLD off-ramps. In-memory plus optional
append-only JSONL file. Deliberately tiny — audit, don't over-model.
"""
import json
import os
from datetime import datetime

REQUESTED = "REQUESTED"
VALIDATED = "VALIDATED"
FILLED = "FILLED"
REJECTED = "REJECTED"
NO_CHANGE = "NO_CHANGE"
HOLD = "HOLD"


def make_record(code="", action="HOLD", status=REQUESTED, **fields):
    rec = {"time": datetime.now().isoformat(timespec="seconds"),
           "code": str(code or ""), "action": str(action or "HOLD").upper(),
           "status": status}
    rec.update(fields)
    return rec


class OrderJournal:
    def __init__(self, path=None):
        self.path = path
        self.records = []

    def add(self, record=None, **fields):
        rec = record or make_record(**fields)
        self.records.append(rec)
        if self.path:
            try:
                parent = os.path.dirname(os.path.abspath(self.path))
                os.makedirs(parent, exist_ok=True)
                with open(self.path, "a", encoding="utf-8") as f:
                    f.write(json.dumps(rec, ensure_ascii=False, default=str) + "\n")
            except OSError:
                pass  # journaling must never break execution
        return rec

    def recent(self, limit=100):
        return self.records[-limit:]
