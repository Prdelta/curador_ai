"""Utilidades de rutas para CuradorAI."""

from __future__ import annotations

from pathlib import Path
from typing import Optional


def get_project_root() -> Path:
    """
    Retorna la raíz del proyecto (directorio que contiene app/).
    
    Returns:
        Path absoluto a la raíz del proyecto
    """
    return Path(__file__).resolve().parent.parent.parent


def ensure_dir(path: Path | str, mode: int = 0o755) -> Path:
    """
    Crea un directorio si no existe.
    
    Args:
        path: Ruta del directorio
        mode: Permisos (default 0o755)
        
    Returns:
        Path del directorio creado
    """
    path = Path(path)
    path.mkdir(parents=True, exist_ok=True, mode=mode)
    return path


def resolve_path(path: Path | str, base: Optional[Path] = None) -> Path:
    """
    Resuelve una ruta relativa a una base.
    
    Args:
        path: Ruta a resolver
        base: Directorio base (default: raíz del proyecto)
        
    Returns:
        Path absoluto resuelto
    """
    path = Path(path)
    if path.is_absolute():
        return path
    base = base or get_project_root()
    return (base / path).resolve()


def get_data_dir(subdir: str = "") -> Path:
    """
    Retorna el directorio de datos del proyecto.
    
    Args:
        subdir: Subdirectorio opcional
        
    Returns:
        Path al directorio de datos
    """
    root = get_project_root()
    data_dir = root / "data"
    if subdir:
        data_dir = data_dir / subdir
    ensure_dir(data_dir)
    return data_dir


def find_latest_file(directory: Path | str, pattern: str = "*") -> Optional[Path]:
    """
    Encuentra el archivo más reciente en un directorio.
    
    Args:
        directory: Directorio a buscar
        pattern: Patrón glob (default: "*")
        
    Returns:
        Path al archivo más reciente o None si no hay archivos
    """
    directory = Path(directory)
    if not directory.exists():
        return None
    files = list(directory.glob(pattern))
    if not files:
        return None
    return max(files, key=lambda f: f.stat().st_mtime)