"""Market-data providers.

A provider is the *only* component that knows where bars come from.
Implement :class:`DataProvider` (``get_bars`` / ``codes`` /
``trade_dates``) for a new source; backtest and paper trading consume
``Bar`` objects and never touch raw files/APIs.

Shipped implementations: in-memory (tests/synthetic), CSV directory,
and a read-only SQLite table ``daily_bars(code,date,open,high,low,
close,vol)``. Fetchers/downloaders for any real vendor are out of
scope for this skeleton — plug yours in behind this interface.
"""
import csv
import os
import sqlite3
from abc import ABC, abstractmethod

from ..core.types import Bar


class DataProvider(ABC):
    @abstractmethod
    def get_bars(self, code, tail=None):
        """Bars for ``code``, ascending by date. ``tail=N`` = last N bars."""

    @abstractmethod
    def codes(self):
        """All available codes."""

    def get_batch(self, codes, tail=None):
        return {c: self.get_bars(c, tail=tail) for c in codes}

    def trade_dates(self, codes=None):
        dates = set()
        for c in (codes or self.codes()):
            dates.update(b.date for b in self.get_bars(c))
        return sorted(dates)


def _tail(bars, tail):
    return bars[-int(tail):] if tail else bars


class MemoryProvider(DataProvider):
    """Dict-backed provider; the test/demo workhorse."""

    def __init__(self, bars_by_code=None):
        self._data = {}
        for code, bars in (bars_by_code or {}).items():
            self.add(code, bars)

    def add(self, code, bars):
        self._data[str(code)] = sorted(
            (b if isinstance(b, Bar) else Bar(code=str(code), **b) for b in bars),
            key=lambda b: b.date)
        return self

    def get_bars(self, code, tail=None):
        return _tail(list(self._data.get(str(code), [])), tail)

    def codes(self):
        return sorted(self._data)


class CsvProvider(DataProvider):
    """``<path>/<code>.csv`` files with header
    ``date,open,high,low,close,vol`` (extra columns ignored)."""

    def __init__(self, path):
        self.path = str(path)

    def codes(self):
        if not os.path.isdir(self.path):
            return []
        return sorted(
            os.path.splitext(f)[0] for f in os.listdir(self.path)
            if f.lower().endswith(".csv"))

    def get_bars(self, code, tail=None):
        fp = os.path.join(self.path, f"{code}.csv")
        if not os.path.exists(fp):
            return []
        with open(fp, newline="", encoding="utf-8") as f:
            rows = list(csv.DictReader(f))
        bars = [Bar(code=str(code), date=r["date"],
                     open=float(r.get("open") or 0), high=float(r.get("high") or 0),
                     low=float(r.get("low") or 0), close=float(r.get("close") or 0),
                     vol=float(r.get("vol") or 0)) for r in rows]
        return _tail(sorted(bars, key=lambda b: b.date), tail)


class SqliteProvider(DataProvider):
    """Read-only SQLite ``daily_bars`` table (schema in module docstring).
    Missing database/table simply yields no bars — fetchers that
    populate it are intentionally not part of the skeleton."""

    def __init__(self, db_path):
        self.db_path = str(db_path)
        self._con = None

    def _connect(self):
        if self._con is None and os.path.exists(self.db_path):
            self._con = sqlite3.connect(self.db_path, timeout=30,
                                        check_same_thread=False)
            self._con.row_factory = sqlite3.Row
        return self._con

    def close(self):
        if self._con is not None:
            self._con.close()
            self._con = None

    def get_bars(self, code, tail=None):
        con = self._connect()
        if con is None:
            return []
        try:
            if tail:
                rows = con.execute(
                    "SELECT date,open,high,low,close,vol FROM ("
                    " SELECT date,open,high,low,close,vol FROM daily_bars"
                    " WHERE code=? ORDER BY date DESC LIMIT ?"
                    ") ORDER BY date", (code, int(tail))).fetchall()
            else:
                rows = con.execute(
                    "SELECT date,open,high,low,close,vol FROM daily_bars"
                    " WHERE code=? ORDER BY date", (code,)).fetchall()
        except sqlite3.Error:
            return []
        return [Bar(code=str(code), date=r["date"], open=r["open"] or 0.0,
                    high=r["high"] or 0.0, low=r["low"] or 0.0,
                    close=r["close"] or 0.0, vol=r["vol"] or 0.0) for r in rows]

    def codes(self):
        con = self._connect()
        if con is None:
            return []
        try:
            return [r[0] for r in con.execute(
                "SELECT DISTINCT code FROM daily_bars ORDER BY code").fetchall()]
        except sqlite3.Error:
            return []
