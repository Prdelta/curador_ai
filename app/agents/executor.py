"""ExecutorAgent — ejecuta el plan respetando la allowlist y las aprobaciones.

Reglas (Sección 3.3 y 5.2 del plan):
- Una herramienta fuera de la allowlist se rechaza sin ejecutarse.
- `control_actuator` (y cualquier tarea marcada `requires_approval`) no se
  ejecuta hasta que exista una aprobación humana en `approvals`. Si no hay
  solicitud, se crea una pendiente y la tarea queda en espera.
- Cada tarea se registra en `events`; el resultado se verifica antes de
  marcarla como completada.
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from pathlib import Path

from app.db import (
    EVENT_AGENTE,
    EVENT_APROBACION,
    SEVERIDAD_ADVERTENCIA,
    SEVERIDAD_ERROR,
    SEVERIDAD_INFO,
    clave_aprobacion,
    marcar_aprobacion_ejecutada,
    obtener_aprobacion,
    registrar_ejecucion_agente,
    registrar_evento,
    solicitar_aprobacion,
)
from app.llm.schemas import Plan
from app.tools.registry import HERRAMIENTAS


@dataclass
class ResultadoTarea:
    id: str
    tool: str
    estado: str  # ok | pendiente_aprobacion | rechazado | error
    detalle: str
    resultado: dict = field(default_factory=dict)
    aprobacion_id: int | None = None

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class ResultadoEjecutor:
    trace_id: str
    resultados: list[ResultadoTarea]
    resumen: dict

    def to_dict(self) -> dict:
        return {
            "trace_id": self.trace_id,
            "resultados": [r.to_dict() for r in self.resultados],
            "resumen": self.resumen,
        }


class ExecutorAgent:
    def __init__(
        self,
        db_path=None,
        registro: dict | None = None,
        context: dict | None = None,
    ):
        self.db_path = Path(db_path) if db_path else None
        # Registro inyectable para pruebas; por defecto la allowlist real.
        self.registro = HERRAMIENTAS if registro is None else registro
        self.context = context or {}

    def _registrar(self, tipo: str, severidad: str, agente: str, payload: dict,
                   trace_id: str) -> None:
        try:
            registrar_evento(
                tipo=tipo,
                severidad=severidad,
                agente=agente,
                payload=json.dumps(payload, ensure_ascii=False),
                trace_id=trace_id,
                path=self.db_path,
            )
        except FileNotFoundError:
            pass

    def _requiere_aprobacion(self, tool: str, tarea) -> bool:
        if getattr(tarea, "requires_approval", False):
            return True
        herramienta = self.registro[tool]
        return bool(
            getattr(herramienta, "requiere_aprobacion", False)
            or (isinstance(herramienta, dict) and herramienta.get("requiere_aprobacion"))
        )

    def _evaluar_aprobacion(self, clave: str, trace_id: str) -> tuple[str, str, int | None]:
        """Devuelve (estado, detalle, id_de_solicitud)."""
        try:
            aprobacion = obtener_aprobacion(clave, path=self.db_path)
            if aprobacion is None:
                id_solicitud = solicitar_aprobacion(clave, path=self.db_path)
                self._registrar(
                    EVENT_APROBACION, SEVERIDAD_ADVERTENCIA, "executor",
                    {"clave": clave, "aprobacion_id": id_solicitud, "estado": "pendiente"},
                    trace_id,
                )
                return "pendiente_aprobacion", "Solicitud de aprobación creada.", id_solicitud
            estado = aprobacion["status"]
            if estado == "pendiente":
                return "pendiente_aprobacion", "Aprobación pendiente.", aprobacion["id"]
            if estado == "rechazado":
                return "rechazado", "La acción fue rechazada por una persona.", aprobacion["id"]
            if estado == "ejecutado":
                return "ejecutado", "La acción ya fue ejecutada.", aprobacion["id"]
            if estado == "aprobado":
                return "aprobado", "Acción aprobada por una persona.", aprobacion["id"]
            return "error", f"Estado de aprobación desconocido: {estado}.", aprobacion["id"]
        except FileNotFoundError:
            return (
                "error",
                "No hay base de datos para verificar la aprobación; no se ejecuta.",
                None,
            )

    def _ejecutar(self, tarea, trace_id: str) -> ResultadoTarea:
        herramienta = self.registro[tarea.tool]
        fn = herramienta.fn if hasattr(herramienta, "fn") else herramienta["fn"]
        params = dict(tarea.params)
        params.update(self.context)
        try:
            salida = fn(**params)
            if not isinstance(salida, dict):
                raise TypeError("La herramienta debe devolver un dict")
            detalle = str(salida.get("motivo", "Ejecutada y verificada."))
            severidad = SEVERIDAD_INFO
            estado = "ok"
        except Exception as exc:  # noqa: BLE001 — se reporta, no se oculta
            salida = {}
            detalle = f"{type(exc).__name__}: {exc}"
            severidad = SEVERIDAD_ERROR
            estado = "error"

        self._registrar(
            EVENT_AGENTE, severidad, "executor",
            {"tarea": tarea.id, "tool": tarea.tool, "estado": estado,
             "resultado": salida}, trace_id,
        )
        return ResultadoTarea(
            id=tarea.id, tool=tarea.tool, estado=estado, detalle=detalle,
            resultado=salida,
        )

    def ejecutar(self, plan: Plan) -> ResultadoEjecutor:
        resultados: list[ResultadoTarea] = []

        for tarea in plan.tareas:
            # 1. Allowlist
            if tarea.tool not in self.registro:
                resultado = ResultadoTarea(
                    tarea.id, tarea.tool, "rechazado",
                    "Herramienta fuera de la allowlist.",
                )
                self._registrar(
                    EVENT_AGENTE, SEVERIDAD_ERROR, "executor",
                    {"tarea": tarea.id, "tool": tarea.tool,
                     "estado": "rechazado", "motivo": resultado.detalle},
                    plan.trace_id,
                )
                resultados.append(resultado)
                continue

            # 2. Aprobación humana
            if self._requiere_aprobacion(tarea.tool, tarea):
                clave = clave_aprobacion(plan.trace_id, tarea.id, tarea.tool)
                estado, detalle, id_aprobacion = self._evaluar_aprobacion(clave, plan.trace_id)
                if estado == "ejecutado":
                    resultados.append(ResultadoTarea(
                        tarea.id, tarea.tool, "ok", detalle,
                        aprobacion_id=id_aprobacion,
                    ))
                    continue
                if estado != "aprobado":
                    resultados.append(ResultadoTarea(
                        tarea.id, tarea.tool, estado, detalle,
                        aprobacion_id=id_aprobacion,
                    ))
                    continue
                # Ejecutar con aprobación
                ejecutada = self._ejecutar(tarea, plan.trace_id)
                ejecutada.aprobacion_id = id_aprobacion
                if ejecutada.estado == "ok" and id_aprobacion is not None:
                    marcar_aprobacion_ejecutada(id_aprobacion, path=self.db_path)
                resultados.append(ejecutada)
                continue

            # 3. Herramienta de bajo riesgo
            resultados.append(self._ejecutar(tarea, plan.trace_id))

        conteo: dict[str, int] = {}
        for r in resultados:
            conteo[r.estado] = conteo.get(r.estado, 0) + 1
        resumen = {
            "tareas": len(resultados),
            "estados": conteo,
            "completado": all(r.estado in ("ok", "rechazado") for r in resultados),
        }

        try:
            registrar_ejecucion_agente(
                trace_id=plan.trace_id,
                agente="executor",
                input_hash=plan.objetivo,
                output=json.dumps(resumen, ensure_ascii=False),
                tokens=None, latency_ms=None, modelo="allowlist local",
                estado="ok", path=self.db_path,
            )
        except FileNotFoundError:
            pass

        return ResultadoEjecutor(plan.trace_id, resultados, resumen)
