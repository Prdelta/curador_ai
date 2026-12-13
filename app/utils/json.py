"""Utilidades JSON para CuradorAI."""

from __future__ import annotations

import json
from typing import Any, TypeVar

T = TypeVar("T")


def safe_json_loads(text: str, default: T | None = None) -> T | None:
    """
    Parsea JSON de forma segura.
    
    Args:
        text: String JSON a parsear
        default: Valor por defecto si falla el parseo
        
    Returns:
        Objeto parseado o default
    """
    try:
        return json.loads(text)
    except (json.JSONDecodeError, TypeError, AttributeError):
        return default


def safe_json_dumps(obj: Any, default: str = "", **kwargs) -> str:
    """
    Serializa a JSON de forma segura.
    
    Args:
        obj: Objeto a serializar
        default: String por defecto si falla la serialización
        **kwargs: Argumentos adicionales para json.dumps
        
    Returns:
        String JSON o default
    """
    try:
        return json.dumps(obj, ensure_ascii=False, **kwargs)
    except (TypeError, ValueError, OverflowError):
        return default


def pretty_json(obj: Any) -> str:
    """Serializa a JSON con indentación legible."""
    return safe_json_dumps(obj, default="", indent=2)


def read_json_file(path: str, default: T | None = None) -> T | None:
    """
    Lee y parsea un archivo JSON.
    
    Args:
        path: Ruta al archivo
        default: Valor por defecto si falla
        
    Returns:
        Objeto parseado o default
    """
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except (json.JSONDecodeError, OSError, UnicodeDecodeError):
        return default


def write_json_file(path: str, obj: Any, **kwargs) -> bool:
    """
    Escribe un objeto como JSON a archivo.
    
    Args:
        path: Ruta al archivo
        obj: Objeto a serializar
        **kwargs: Argumentos adicionales para json.dump
        
    Returns:
        True si éxito, False si falla
    """
    try:
        with open(path, "w", encoding="utf-8") as f:
            json.dump(obj, f, ensure_ascii=False, indent=2, **kwargs)
        return True
    except (TypeError, ValueError, OSError):
        return False