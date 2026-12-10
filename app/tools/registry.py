"""Registro de la allowlist de herramientas (Sección 5.2 del plan).

El ExecutorAgent sólo puede invocar herramientas presentes aquí. Las que
tienen `requiere_aprobacion=True` se bloquean hasta que exista una aprobación
humana registrada en la tabla `approvals`.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Callable

from app.tools import actions


@dataclass(frozen=True)
class Herramienta:
    fn: Callable[..., dict]
    descripcion: str
    requiere_aprobacion: bool = False


HERRAMIENTAS: dict[str, Herramienta] = {
    "read_sensor_window": Herramienta(actions.read_sensor_window, "Leer SQLite"),
    "get_forecast": Herramienta(actions.get_forecast, "Ejecutar modelos"),
    "search_docs": Herramienta(actions.search_docs, "RAG"),
    "get_material_profile": Herramienta(actions.get_material_profile, "Leer perfil"),
    "send_telegram": Herramienta(actions.send_telegram, "Notificar"),
    "create_report": Herramienta(actions.create_report, "Generar informe"),
    "update_dashboard": Herramienta(actions.update_dashboard, "Publicar estado"),
    "schedule_task": Herramienta(actions.schedule_task, "Programar recordatorio"),
    "control_actuator": Herramienta(
        actions.control_actuator,
        "Acción física (requiere aprobación humana)",
        requiere_aprobacion=True,
    ),
}


def permitida(tool: str) -> bool:
    return tool in HERRAMIENTAS


def requiere_aprobacion(tool: str) -> bool:
    return tool in HERRAMIENTAS and HERRAMIENTAS[tool].requiere_aprobacion
