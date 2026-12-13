"""Utilidades de tiempo para CuradorAI."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Optional


def parse_iso_datetime(ts: str) -> Optional[datetime]:
    """
    Parsea un timestamp ISO 8601 a datetime aware (UTC).
    
    Args:
        ts: Timestamp en formato ISO 8601 (ej: "2026-12-11T10:30:00Z" o "2026-12-11T10:30:00+00:00")
        
    Returns:
        datetime aware en UTC o None si falla el parseo
    """
    if not ts:
        return None
    try:
        # Normalizar Z a +00:00 para fromisoformat
        normalized = ts.replace("Z", "+00:00")
        dt = datetime.fromisoformat(normalized)
        # Asegurar que sea aware en UTC
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        else:
            dt = dt.astimezone(timezone.utc)
        return dt
    except (ValueError, AttributeError):
        return None


def format_time_utc(ts: Optional[str]) -> str:
    """
    Formatea un timestamp ISO a string legible en UTC.
    
    Args:
        ts: Timestamp en formato ISO 8601 o None
        
    Returns:
        String formateado como "YYYY-MM-DD HH:MM:SS UTC" o "N/A"
    """
    dt = parse_iso_datetime(ts)
    if dt is None:
        return "N/A"
    return dt.strftime("%Y-%m-%d %H:%M:%S UTC")


def format_time_short(ts: Optional[str]) -> str:
    """
    Formatea un timestamp ISO a string corto en UTC.
    
    Args:
        ts: Timestamp en formato ISO 8601 o None
        
    Returns:
        String formateado como "HH:MM:SS" o "N/A"
    """
    dt = parse_iso_datetime(ts)
    if dt is None:
        return "N/A"
    return dt.strftime("%H:%M:%S")


def format_date_short(ts: Optional[str]) -> str:
    """
    Formatea un timestamp ISO a fecha corta.
    
    Args:
        ts: Timestamp en formato ISO 8601 o None
        
    Returns:
        String formateado como "YYYY-MM-DD" o "N/A"
    """
    dt = parse_iso_datetime(ts)
    if dt is None:
        return "N/A"
    return dt.strftime("%Y-%m-%d")


def now_utc() -> datetime:
    """Retorna el datetime actual en UTC (aware)."""
    return datetime.now(timezone.utc)


def iso_now() -> str:
    """Retorna el timestamp actual en formato ISO 8601 UTC."""
    return now_utc().isoformat().replace("+00:00", "Z")