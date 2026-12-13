"""Web dashboard: stdlib-only HTTP server + static terminal panel."""
from .app import DashboardService, create_server, main

__all__ = ["DashboardService", "create_server", "main"]
