"""Cliente API tipado para CuradorAI."""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Optional

from starlette.testclient import TestClient

from app.config import settings
from app.main import app as fastapi_app
from app.utils.time import parse_iso_datetime

logger = logging.getLogger(__name__)


@dataclass
class SensorStatus:
    """Estado del sensor."""
    estado: str
    filas: int
    fuente: str
    ultima: dict | None = None
    minutos_con_datos: int | None = None
    ventana_minutos: int | None = None
    huecos_minutos: list | None = None


@dataclass
class CuradorEstado:
    """Estado completo del curador."""
    sensor: SensorStatus
    riesgo: str
    motivo: str
    ultimo_evento: dict | None = None
    deliberacion: dict | None = None
    confianza: float = 0.0


class CuradorApiClient:
    """Cliente tipado para la API interna de CuradorAI."""

    def __init__(self, test_client: Optional[TestClient] = None):
        self._client = test_client or TestClient(fastapi_app)
        self._base_url = settings.llama_base_url

    def _get(self, path: str, params: Optional[dict] = None) -> dict:
        """Realiza GET y retorna JSON o dict vacío en error."""
        try:
            r = self._client.get(path, params=params)
            if r.status_code == 200:
                return r.json()
            logger.warning("API %s returned %s: %s", path, r.status_code, r.text)
        except Exception as e:
            logger.exception("Error calling API %s: %s", path, e)
        return {}

    def _post(self, path: str, json_data: dict) -> dict:
        """Realiza POST y retorna JSON o dict con error."""
        try:
            r = self._client.post(path, json=json_data)
            if r.status_code == 200:
                return r.json()
            logger.warning("API %s returned %s: %s", path, r.status_code, r.text)
            return {"error": f"Error {r.status_code}: {r.text}"}
        except Exception as e:
            logger.exception("Error calling API %s: %s", path, e)
            return {"error": str(e)}
        return {}

    def get_estado(self) -> CuradorEstado:
        """Obtiene el estado completo del curador."""
        data = self._get("/api/curador/estado")
        if not data:
            return CuradorEstado(
                sensor=SensorStatus(estado="desconocido", filas=0, fuente="N/A"),
                riesgo="desconocido",
                motivo="No se pudo conectar con la API",
                confianza=0.0,
            )

        sensor_data = data.get("sensor", {})
        sensor = SensorStatus(
            estado=sensor_data.get("estado", "desconocido"),
            filas=sensor_data.get("filas", 0),
            fuente=sensor_data.get("fuente", "N/A"),
            ultima=sensor_data.get("ultima"),
            minutos_con_datos=sensor_data.get("minutos_con_datos"),
            ventana_minutos=sensor_data.get("ventana_minutos"),
            huecos_minutos=sensor_data.get("huecos_minutos"),
        )

        return CuradorEstado(
            sensor=sensor,
            riesgo=data.get("riesgo", "desconocido"),
            motivo=data.get("motivo", ""),
            ultimo_evento=data.get("ultimo_evento"),
            deliberacion=data.get("deliberacion"),
            confianza=data.get("confianza", 0.0),
        )

    def get_eventos(self, fecha: Optional[str] = None) -> list[dict]:
        """Obtiene eventos del día."""
        params = {"fecha": fecha} if fecha else None
        data = self._get("/api/curador/eventos", params=params)
        return data.get("eventos", [])

    def get_ultimo_evento(self) -> Optional[dict]:
        """Obtiene el último evento registrado."""
        data = self._get("/api/curador/ultimo_evento")
        return data if data else None

    def get_aprobaciones(self, estado: Optional[str] = None) -> list[dict]:
        """Obtiene lista de aprobaciones."""
        params = {"estado": estado} if estado else None
        data = self._get("/api/curador/aprobaciones", params=params)
        return data.get("aprobaciones", [])

    def consultar_rag(self, pregunta: str, material: str) -> dict:
        """Envía una consulta RAG al curador."""
        return self._post("/api/curador/consulta", {"pregunta": pregunta, "material": material})

    def aprobar(self, solicitud_id: int, decision: str, por: str = "Usuario Dashboard") -> dict:
        """Aprueba o rechaza una solicitud."""
        if decision not in ("aprobado", "rechazado"):
            return {"error": "Decisión inválida"}
        return self._post("/api/curador/aprobar", {
            "solicitud_id": solicitud_id,
            "decision": decision,
            "por": por,
        })

    def health_check(self) -> bool:
        """Verifica si la API está disponible."""
        try:
            r = self._client.get("/health")
            return r.status_code == 200
        except Exception:
            return False


# Singleton para uso global
_api_client: Optional[CuradorApiClient] = None


def get_api_client() -> CuradorApiClient:
    """Retorna la instancia singleton del cliente API."""
    global _api_client
    if _api_client is None:
        _api_client = CuradorApiClient()
    return _api_client