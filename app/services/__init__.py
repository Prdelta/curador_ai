"""Capa de servicios para CuradorAI."""

from app.services.api_client import CuradorApiClient, get_api_client
from app.services.dashboard import DashboardService

__all__ = [
    "CuradorApiClient",
    "get_api_client",
    "DashboardService",
]