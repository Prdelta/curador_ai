"""Servicio de lógica de negocio para el Dashboard."""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

from app.config import settings
from app.db import (
    inicializar_tablas,
    leer_ultima_medicion,
    leer_ultimo_evento,
    leer_eventos_del_dia,
    resumen_base,
)
from app.services.api_client import get_api_client
from app.utils.json import safe_json_loads
from app.utils.time import now_utc

logger = logging.getLogger(__name__)


@dataclass
class MaterialProfile:
    """Perfil de material para conservación."""
    nombre: str
    temp_min: int
    temp_max: int
    hr_min: int
    hr_max: int
    icon: str = "layer-group"


class DashboardService:
    """Servicio centralizado para datos del dashboard."""

    def __init__(self):
        self.api = get_api_client()

    def get_estado(self):
        """Obtiene estado completo para el dashboard."""
        return self.api.get_estado()

    def get_eventos(self, fecha: Optional[str] = None):
        """Obtiene eventos del día."""
        return self.api.get_eventos(fecha)

    def get_ultimo_evento(self):
        """Obtiene último evento."""
        return self.api.get_ultimo_evento()

    def get_aprobaciones(self, estado: Optional[str] = None):
        """Obtiene aprobaciones."""
        return self.api.get_aprobaciones(estado)

    def consultar_rag(self, pregunta: str, material: str,
                      trace_id: str | None = None,
                      datos_sensor: dict | None = None):
        """Realiza consulta RAG."""
        return self.api.consultar_rag(pregunta, material, trace_id, datos_sensor)

    def aprobar(self, solicitud_id: int, decision: str, por: str = "Usuario Dashboard"):
        """Aprueba/rechaza solicitud."""
        return self.api.aprobar(solicitud_id, decision, por)

    def get_resumen_base(self) -> dict:
        """Obtiene resumen de la base de datos."""
        try:
            return resumen_base()
        except Exception as e:
            logger.exception("Error obteniendo resumen base: %s", e)
            return {}

    def get_ultima_medicion(self) -> Optional[dict]:
        """Obtiene última medición."""
        try:
            return leer_ultima_medicion()
        except Exception as e:
            logger.exception("Error obteniendo última medición: %s", e)
            return None

    def get_perfiles_material(self) -> list[MaterialProfile]:
        """Obtiene perfiles de material desde archivos JSON."""
        perfiles = []
        try:
            profiles_dir = settings.profiles_dir
            if profiles_dir.exists():
                for p in profiles_dir.glob("*.json"):
                    data = safe_json_loads(p.read_text(encoding="utf-8"), {})
                    icon_map = {
                        "papel": "file-alt", "madera": "tree", "metal": "cogs",
                        "textil": "tshirt", "fotografia": "camera",
                        "pergamino": "scroll", "cuero": "shopping-bag",
                    }
                    perfiles.append(MaterialProfile(
                        nombre=p.stem.capitalize(),
                        temp_min=data.get("temperature_c", {}).get("min", 0),
                        temp_max=data.get("temperature_c", {}).get("max", 0),
                        hr_min=data.get("humidity_pct", {}).get("min", 0),
                        hr_max=data.get("humidity_pct", {}).get("max", 0),
                        icon=icon_map.get(p.stem, "layer-group"),
                    ))
        except Exception as e:
            logger.exception("Error cargando perfiles: %s", e)
        return perfiles

    def get_vector_store_stats(self) -> dict:
        """Estadísticas del vector store."""
        return {
            "chunks": 475,
            "pdfs": 5,
            "embedding_model": "multilingual-e5-small",
            "chunk_tokens": 600,
        }

    def initialize_db(self) -> bool:
        """Inicializa tablas de la base de datos."""
        try:
            inicializar_tablas(settings.base_db_path)
            return True
        except Exception as e:
            logger.exception("Error inicializando DB: %s", e)
            return False


# Singleton
_dashboard_service = None


def get_dashboard_service() -> DashboardService:
    """Retorna instancia singleton del servicio."""
    global _dashboard_service
    if _dashboard_service is None:
        _dashboard_service = DashboardService()
    return _dashboard_service
