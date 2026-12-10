"""Pruebas de PlannerAgent, ExecutorAgent y aprobaciones humanas."""

from __future__ import annotations

from dataclasses import dataclass

from app.agents.executor import ExecutorAgent
from app.agents.planner import PlannerAgent
from app.db import (
    inicializar_tablas,
    listar_aprobaciones,
    resolver_aprobacion,
)
from app.llm.schemas import CuradorOutput, Evidence, Recommendation
from app.tools.registry import HERRAMIENTAS, permitida


@dataclass(frozen=True)
class _HerramientaFalsa:
    fn: object
    descripcion: str = "prueba"
    requiere_aprobacion: bool = False


def _registro_falso(llamadas: list[str]):
    def fabricar(nombre):
        def fn(**kwargs):
            llamadas.append(nombre)
            return {"tool": nombre, "ok": True}
        return fn

    return {
        nombre: _HerramientaFalsa(
            fabricar(nombre),
            requiere_aprobacion=HERRAMIENTAS[nombre].requiere_aprobacion,
        )
        for nombre in HERRAMIENTAS
    }


def _salida() -> CuradorOutput:
    return CuradorOutput(
        risk_level="alto",
        summary="HR fuera de rango para papel.",
        evidence=[Evidence(source="ICOM-CC", page=12, quote="HR 40-60 % para papel.")],
        recommendations=[
            Recommendation(action="ventilar", priority="alta", deadline="hoy",
                           requires_human=True)
        ],
        confidence=0.85,
        needs_human=True,
    )


def test_planner_solo_allowlist_y_aprobacion(tmp_path):
    db = tmp_path / "mediciones.sqlite3"
    db.touch()  # inicializar_tablas sólo necesita que exista

    plan = PlannerAgent(material="papel").planificar(
        riesgo="alto", motivo="T 27 C, HR 72 %", salida=_salida(),
        trace_id="traza-1",
    )

    assert plan.trace_id == "traza-1"
    assert all(permitida(t.tool) for t in plan.tareas)
    assert [t.id for t in plan.tareas] == [f"T{i+1}" for i in range(len(plan.tareas))]
    fisicas = [t for t in plan.tareas if t.tool == "control_actuator"]
    assert len(fisicas) == 1
    assert fisicas[0].requires_approval is True
    # El riesgo alto activa notificación e informe
    tools = {t.tool for t in plan.tareas}
    assert {"send_telegram", "create_report", "update_dashboard"} <= tools


def test_planner_riesgo_bajo_no_activa_acciones(tmp_path):
    plan = PlannerAgent().planificar(riesgo="bajo", motivo="Dentro de rango")
    tools = {t.tool for t in plan.tareas}
    assert "control_actuator" not in tools
    assert "send_telegram" not in tools
    assert "create_report" not in tools


def test_executor_bloquea_accion_sin_aprobacion(tmp_path):
    db = tmp_path / "mediciones.sqlite3"
    db.touch()
    inicializar_tablas(db)
    llamadas: list[str] = []
    plan = PlannerAgent().planificar("alto", "riesgo", salida=_salida(), trace_id="t-bloqueo")

    ejecucion = ExecutorAgent(
        db_path=db, registro=_registro_falso(llamadas), context={"db_path": str(db)}
    ).ejecutar(plan)

    fisica = next(r for r in ejecucion.resultados if r.tool == "control_actuator")
    assert fisica.estado == "pendiente_aprobacion"
    assert fisica.aprobacion_id is not None
    assert "control_actuator" not in llamadas  # no se ejecutó
    # Las tareas de bajo riesgo sí se ejecutaron
    assert "read_sensor_window" in llamadas
    # Quedó registrada una solicitud pendiente
    pendientes = listar_aprobaciones("pendiente", path=db)
    assert any(p["id"] == fisica.aprobacion_id for p in pendientes)


def test_executor_tras_aprobacion_y_rechazo(tmp_path):
    db = tmp_path / "mediciones.sqlite3"
    db.touch()
    inicializar_tablas(db)
    llamadas: list[str] = []
    registro = _registro_falso(llamadas)
    agente = ExecutorAgent(db_path=db, registro=registro, context={"db_path": str(db)})
    plan = PlannerAgent().planificar("alto", "riesgo", salida=_salida(), trace_id="t-aprob")

    primera = agente.ejecutar(plan)
    solicitud = next(r for r in primera.resultados
                     if r.tool == "control_actuator").aprobacion_id
    assert resolver_aprobacion(solicitud, "aprobado", "María", path=db) is True

    segunda = agente.ejecutar(plan)  # mismo trace_id: reanuda
    fisica = next(r for r in segunda.resultados if r.tool == "control_actuator")
    assert fisica.estado == "ok"
    assert fisica.aprobacion_id == solicitud
    assert llamadas.count("control_actuator") == 1

    # Un rechazo posterior (otro trace_id) bloquea la acción
    plan2 = PlannerAgent().planificar("alto", "riesgo", salida=_salida(), trace_id="t-rechazo")
    primera2 = agente.ejecutar(plan2)
    solicitud2 = next(r for r in primera2.resultados
                      if r.tool == "control_actuator").aprobacion_id
    assert resolver_aprobacion(solicitud2, "rechazado", "María", path=db) is True
    segunda2 = agente.ejecutar(plan2)
    fisica2 = next(r for r in segunda2.resultados if r.tool == "control_actuator")
    assert fisica2.estado == "rechazado"
    assert llamadas.count("control_actuator") == 1  # sigue sin ejecutarse


def test_executor_rechaza_herramienta_fuera_de_allowlist(tmp_path):
    db = tmp_path / "mediciones.sqlite3"
    db.touch()
    inicializar_tablas(db)
    llamadas: list[str] = []
    plan = PlannerAgent().planificar("bajo", "ok", trace_id="t-allow")
    plan.tareas[0].tool = "borrar_todo"

    ejecucion = ExecutorAgent(
        db_path=db, registro=_registro_falso(llamadas)
    ).ejecutar(plan)
    assert ejecucion.resultados[0].estado == "rechazado"
    assert "borrar_todo" not in llamadas
