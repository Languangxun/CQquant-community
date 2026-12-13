"""Broker adapter protocol — deliberately only a protocol.

The skeleton ships no live-trading code. To go live, implement this
interface against your broker's API *outside* this package and keep
the deterministic RiskManager gate in front of order submission.
Subclassing is optional; duck-typing against these methods is enough.
"""
from abc import ABC, abstractmethod


class Broker(ABC):
    @abstractmethod
    def place_order(self, code, side, shares, price=None):
        """Submit an order; return a broker order id (str)."""

    @abstractmethod
    def order_status(self, order_id):
        """Return a status string, e.g. NEW/FILLED/REJECTED/CANCELLED."""

    @abstractmethod
    def positions(self):
        """Return {code: shares} as reported by the broker."""

    @abstractmethod
    def cash(self):
        """Return available cash as float."""
