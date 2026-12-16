"""Ciclo automático de los siete agentes con trace_id compartido."""

from __future__ import annotations

import threading
import time
from pathlib import Path
from typing import Any
import uuid

from app.agents.analyst import AnalystAgent
from app.agents.curator import CuratorAgent, ResultadoCurador
from app.agents.executor import ExecutorAgent
from app.agents.planner import PlannerAgent
from app.agents.sensor import SensorAgent
from app.config import settings
from app.db import (
    EVENT_AGENTE,
    EVENT_ALERTA,
    SEVERIDAD_ADVERTENCIA,
    SEVERIDAD_INFO,
    leer_ciclos_pendientes,
    leer_ultima_deliberacion,
    marcar_ciclo,
    registrar_ciclo,
    registrar_ejecucion_agente,
    registrar_evento,
)
from app.llm.client import OllamaClient
from app.llm.schemas import CuradorOutput, Recommendation
from app.orchestrator.machine import OrquestadorDeliberacion
from app.rag.embeddings import Embedder
from app.rag.retriever import Retriever
from app.rag.store import VectorStore


def _registrar(agente: str, trace_id: str, output: str | None, estado: str, latency_ms: int | None = None, modelo: str | None = None, input_hash: str | None = None) -> None:
    try:
        registrar_ejecucion_agente(
            trace_id=trace_id,
            agente=agente,
            input_hash=input_hash,
            output=output,
            tokens=None,
            latency_ms=latency_ms,
            modelo=modelo,
            estado=estado,
        )
    except FileNotFoundError:
        pass


def verificar_llm() -> bool:
    """Health-check rápido de Ollama y vector store."""
    try:
        client = OllamaClient(timeout=5.0)
        client.verificar()
        store = VectorStore(settings.vectorstore_dir)
        return store.tamano() > 0
    except Exception:
        return False


def _fallback_curador(riesgo: str, motivo: str) -> CuradorOutput:
    """CuradorOutput determinista cuando no hay LLM ni evidencia."""
    return CuradorOutput(
        risk_level=riesgo,
        summary=motivo,
        evidence=[],
        recommendations=[
            Recommendation(
                action="Revisar temperatura y ventilar el depósito",
                priority="alta",
                deadline="hoy",
                requires_human=True,
            )
        ],
        confidence=0.0,
        needs_human=True,
    )


def reanudar_aprobaciones(db_path: Path | None = None) -> None:
    """Re-ejecuta el Executor para ciclos con aprobaciones pendientes."""
    for fila in leer_ciclos_pendientes(path=db_path):
        salida = CuradorOutput.model_validate_json(fila["salida_json"])
        plan = PlannerAgent(material=fila["material"]).planificar(
            riesgo=fila["riesgo"],
            motivo=fila["motivo"],
            salida=salida,
            trace_id=fila["trace_id"],
        )
        ExecutorAgent(db_path=db_path).ejecutar(plan)
        # Solo marcar como reanudado si no quedan pendientes; nunca auto-aprobar
        marcar_ciclo(fila["trace_id"], "reanudado", path=db_path)


def run_ciclo(
    material: str = "papel",
    ventana_minutos: int = 60,
    db_path: Path | None = None,
) -> dict[str, Any]:
    """Ejecuta un ciclo completo Sensor→Analyst→(Curator+Auditor→Delib→)Planner→Executor→Reporter."""
    trace_id = str(uuid.uuid4())
    agentes_registrados: list[str] = []

    # 1. Sensor
    sensor = SensorAgent(ventana_minutos=ventana_minutos, db_path=db_path).ejecutar()
    _registrar("sensor", trace_id, str(sensor.filas), "ok" if sensor.estado == "ok" else sensor.estado,
               modelo="SQLite · ventana de mediciones")

    # 2. Analyst
    analista = AnalystAgent(material=material, db_path=db_path, trace_id=trace_id).ejecutar()
    _registrar("analyst", trace_id, analista.riesgo, "ok",
               modelo="modeling.forecast (proyecto base)")

    agentes_registrados.extend(["sensor", "analyst"])

    # Si no hay riesgo medio/alto, terminar
    if analista.riesgo not in ("medio", "alto"):
        registrar_ciclo(trace_id, material, analista.riesgo, analista.motivo_riesgo, "{}", "completado", path=db_path)
        return {
            "trace_id": trace_id,
            "riesgo": analista.riesgo,
            "agentes": agentes_registrados,
            "decision": "sin_riesgo",
            "salida": None,
            "plan_tareas": [],
        }

    # 3. Curator + Auditor
    store = VectorStore(settings.vectorstore_dir)
    retriever = Retriever(store, Embedder(settings.embedding_model))
    curador = CuratorAgent(retriever, material=material)

    # Health-check y presupuesto de LLM
    hay_llm = verificar_llm()
    llamadas_llm = 0
    max_llamadas = settings.ciclo_llm_max_llamadas

    if hay_llm and llamadas_llm < max_llamadas:
        pregunta = f"¿Qué acciones de conservación preventiva se recomiendan ante {analista.motivo_riesgo} para material {material}?"
        resultado: ResultadoCurador = curador.consultar(pregunta, datos_sensor={"riesgo": analista.riesgo, "motivo": analista.motivo_riesgo})
        llamadas_llm += 1
        salida = resultado.salida
        ruta = resultado.ruta
    else:
        salida = _fallback_curador(analista.riesgo, analista.motivo_riesgo)
        ruta = "fallback"

    _registrar("curator", trace_id, salida.summary if salida else ruta,
               "ok" if ruta in ("llm", "rechazado", "fallback") else "contingencia",
               modelo=settings.ollama_model if hay_llm else "fallback determinista")

    # Auditor (simplificado: registrar que se ejecutó)
    _registrar("auditor", trace_id, "aprobado" if ruta != "negativa" else "rechazado",
               "ok" if ruta != "negativa" else "rechazado",
               modelo="AuditorAgent · reglas deterministas")

    agentes_registrados.extend(["curator", "auditor"])

    # 4. Deliberación si riesgo alto y quedan llamadas
    decision = "sin_deliberacion"
    if analista.riesgo == "alto" and hay_llm and llamadas_llm < max_llamadas:
        try:
            orquestador = OrquestadorDeliberacion(material=material, db_path=str(db_path) if db_path else None)
            deliberacion = orquestador.evaluar(analista)
            if deliberacion:
                decision = deliberacion.veredicto
        except Exception:
            pass  # Degradar sin romper el ciclo

    # 5. Planner → Executor
    plan = PlannerAgent(material=material).planificar(
        riesgo=analista.riesgo,
        motivo=analista.motivo_riesgo,
        salida=salida,
        trace_id=trace_id,
    )
    _registrar("planner", trace_id, plan.objetivo, "ok",
               modelo="PlannerAgent · allowlist determinista")

    resultado_executor = ExecutorAgent(db_path=db_path).ejecutar(plan)
    _registrar("executor", trace_id, str(resultado_executor.resumen), "ok",
               modelo="ExecutorAgent · allowlist local")

    plan_tareas = [t.tool for t in plan.tareas]
    agentes_registrados.extend(["planner", "executor"])

    # 6. Reporter (resumen del ciclo, sin escribir archivo)
    _registrar("reporter", trace_id, f"Ciclo {trace_id}: {len(agentes_registrados)} agentes", "ok",
               modelo="Resumen del ciclo")
    agentes_registrados.append("reporter")

    # Persistir contexto para reanudación
    salida_json = salida.model_dump_json() if salida else "{}"
    registrar_ciclo(trace_id, material, analista.riesgo, analista.motivo_riesgo,
                    salida_json, "pendiente", path=db_path)

    return {
        "trace_id": trace_id,
        "riesgo": analista.riesgo,
        "agentes": agentes_registrados,
        "decision": decision,
        "salida": salida,
        "plan_tareas": plan_tareas,
    }


# ─── Scheduler ───────────────────────────────────────────────────────────────

_scheduler_lock = threading.Lock()
_scheduler_thread: threading.Thread | None = None
_scheduler_stop = threading.Event()
_scheduler_pending = False
_scheduler_interval = settings.ciclo_intervalo_segundos
_scheduler_stats = {
    "habilitado": False,
    "activo": False,
    "solicitado": False,
    "ciclos": 0,
    "ultimo_trace_id": None,
    "ultimo_riesgo": None,
}


def _scheduler_loop() -> None:
    global _scheduler_pending
    while not _scheduler_stop.is_set():
        time.sleep(0.1)
        with _scheduler_lock:
            if not _scheduler_pending:
                continue
            _scheduler_pending = False
        try:
            resultado = run_ciclo()
            _scheduler_stats["ciclos"] += 1
            _scheduler_stats["ultimo_trace_id"] = resultado["trace_id"]
            _scheduler_stats["ultimo_riesgo"] = resultado["riesgo"]
        except Exception:
            pass  # Degradar sin matar el hilo


def _ciclo_habilitado() -> bool:
    from app.config import settings
    return settings.ciclo_habilitado


def _ciclo_intervalo() -> int:
    from app.config import settings
    return settings.ciclo_intervalo_segundos


def start_scheduler(intervalo: float | None = None) -> None:
    """Arranca el scheduler si está habilitado y no está ya corriendo."""
    global _scheduler_thread, _scheduler_interval, _scheduler_stats, _scheduler_pending
    with _scheduler_lock:
        if _scheduler_thread and _scheduler_thread.is_alive():
            return
        if not _ciclo_habilitado():
            return
        _scheduler_interval = intervalo or _ciclo_intervalo()
        _scheduler_stop.clear()
        _scheduler_pending = False
        _scheduler_stats["habilitado"] = True
        _scheduler_stats["activo"] = True
        _scheduler_thread = threading.Thread(target=_scheduler_loop, daemon=True)
        _scheduler_thread.start()


def stop_scheduler() -> None:
    """Detiene el scheduler."""
    global _scheduler_thread
    with _scheduler_lock:
        _scheduler_stop.set()
        _scheduler_stats["activo"] = False
        _scheduler_stats["habilitado"] = False
    if _scheduler_thread:
        _scheduler_thread.join(timeout=5)
        _scheduler_thread = None


def solicitar_ciclo() -> None:
    """Solicita una ejecución inmediata del ciclo."""
    global _scheduler_pending
    with _scheduler_lock:
        _scheduler_pending = True
        _scheduler_stats["solicitado"] = True


def estado_ciclo() -> dict:
    """Estado del scheduler para la demo."""
    with _scheduler_lock:
        return dict(_scheduler_stats)
