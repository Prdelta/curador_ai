"""Ciclo automático de los siete agentes con trace_id compartido."""

from __future__ import annotations

import threading
import logging
from pathlib import Path
from typing import Any
import uuid
from datetime import datetime, timezone

from app.agents.analyst import AnalystAgent
from app.agents.curator import CuratorAgent, ResultadoCurador
from app.agents.executor import ExecutorAgent
from app.agents.planner import PlannerAgent
from app.agents.reporter import generar_informe
from app.agents.sensor import SensorAgent
from app.config import settings
from app.db import (
    leer_ciclos_pendientes,
    obtener_aprobacion,
    clave_aprobacion,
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

log = logging.getLogger(__name__)


def _registrar(agente: str, trace_id: str, output: str | None, estado: str,
               latency_ms: int | None = None, modelo: str | None = None,
               input_hash: str | None = None, db_path: Path | None = None) -> None:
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
            path=db_path,
        )
    except FileNotFoundError:
        pass


def verificar_llm() -> bool:
    """Health-check rápido de Ollama y vector store."""
    try:
        client = OllamaClient(timeout=5.0)
        tags = client.verificar()
        modelos = {item.get("name") for item in tags.get("models", [])}
        if settings.ollama_model not in modelos:
            return False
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


class _CicloLLMBudget:
    """Cliente compartido que aplica timeout y máximo de llamadas por ciclo."""

    def __init__(self, max_llamadas: int, timeout: float):
        self.max_llamadas = max(0, max_llamadas)
        self.timeout = timeout
        self.llamadas = 0
        self._client = OllamaClient(timeout=timeout)

    def chat_json(self, messages: list[dict]) -> str:
        if self.llamadas >= self.max_llamadas:
            raise RuntimeError("Se agotó el presupuesto de llamadas LLM de este ciclo.")
        self.llamadas += 1
        return self._client.chat_json(messages)

    def chat(self, messages: list[dict], temperature: float | None = None) -> str:
        if self.llamadas >= self.max_llamadas:
            raise RuntimeError("Se agotó el presupuesto de llamadas LLM de este ciclo.")
        self.llamadas += 1
        return self._client.chat(messages, temperature=temperature)


def _ejecutar_reporter(trace_id: str, db_path: Path | None,
                       agentes_registrados: list[str]) -> None:
    """Genera y actualiza el informe diario con los eventos disponibles."""
    fecha = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    ruta = settings.reports_dir / f"informe_diario_{fecha}.md"
    try:
        informe = generar_informe(fecha=fecha, db_path=db_path)
        ruta.parent.mkdir(parents=True, exist_ok=True)
        ruta.write_text(informe, encoding="utf-8")
        _registrar("reporter", trace_id, str(ruta), "ok",
                   modelo="ReporterAgent · resumen de eventos", db_path=db_path)
        registrar_evento(
            tipo="informe_generado", severidad="info", agente="reporter",
            payload=f"Informe diario actualizado: {ruta.name}", trace_id=trace_id,
            path=db_path,
        )
    except Exception as exc:
        log.exception("No se pudo generar el informe diario del ciclo %s", trace_id)
        _registrar("reporter", trace_id, str(exc), "error",
                   modelo="ReporterAgent · resumen de eventos", db_path=db_path)
    agentes_registrados.append("reporter")


def reanudar_aprobaciones(db_path: Path | None = None) -> None:
    """Re-ejecuta el Executor para ciclos con aprobaciones pendientes."""
    for fila in leer_ciclos_pendientes(path=db_path):
        try:
            salida = CuradorOutput.model_validate_json(fila["salida_json"])
            plan = PlannerAgent(material=fila["material"]).planificar(
                riesgo=fila["riesgo"], motivo=fila["motivo"], salida=salida,
                trace_id=fila["trace_id"],
            )
            # Only retry approval-gated tasks. Re-running the full plan could
            # resend notifications or duplicate reports after an API restart.
            tareas_aprobadas = []
            for tarea in plan.tareas:
                if not tarea.requires_approval:
                    continue
                clave = clave_aprobacion(plan.trace_id, tarea.id, tarea.tool)
                aprobacion = obtener_aprobacion(clave, path=db_path)
                if aprobacion is None or aprobacion["status"] in ("pendiente", "aprobado"):
                    tareas_aprobadas.append(tarea)
            plan.tareas = tareas_aprobadas
            resultado = ExecutorAgent(db_path=db_path).ejecutar(plan)
            pendientes = resultado.resumen.get("estados", {}).get("pendiente_aprobacion", 0)
            errores = resultado.resumen.get("estados", {}).get("error", 0)
            if pendientes == 0 and errores == 0:
                marcar_ciclo(fila["trace_id"], "reanudado", path=db_path)
        except Exception:
            log.exception("No se pudo reanudar el ciclo HITL %s", fila.get("trace_id"))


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
               modelo="SQLite · ventana de mediciones", db_path=db_path)

    # 2. Analyst
    analista = AnalystAgent(material=material, db_path=db_path, trace_id=trace_id).ejecutar()
    _registrar("analyst", trace_id, analista.riesgo, "ok",
               modelo="modeling.forecast (proyecto base)", db_path=db_path)

    agentes_registrados.extend(["sensor", "analyst"])

    # Si no hay riesgo medio/alto, terminar
    if analista.riesgo not in ("medio", "alto"):
        _ejecutar_reporter(trace_id, db_path, agentes_registrados)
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

    # Health-check y presupuesto compartido, incluido para la deliberación.
    hay_llm = verificar_llm()
    presupuesto_llm = _CicloLLMBudget(
        settings.ciclo_llm_max_llamadas,
        settings.ciclo_llm_timeout_segundos,
    )

    if hay_llm and presupuesto_llm.llamadas < presupuesto_llm.max_llamadas:
        curador = CuratorAgent(retriever, material=material, client=presupuesto_llm)
        pregunta = f"¿Qué acciones de conservación preventiva se recomiendan ante {analista.motivo_riesgo} para material {material}?"
        resultado: ResultadoCurador = curador.consultar(pregunta, datos_sensor={"riesgo": analista.riesgo, "motivo": analista.motivo_riesgo})
        salida = resultado.salida
        ruta = resultado.ruta
    else:
        salida = _fallback_curador(analista.riesgo, analista.motivo_riesgo)
        ruta = "fallback"

    curator_state = "ok" if ruta in ("llm", "rechazado", "fallback", "negativa") else "contingencia"
    _registrar("curator", trace_id, salida.summary if salida else ruta, curator_state,
               modelo=settings.ollama_model if hay_llm else "fallback determinista",
               db_path=db_path)

    # CuratorAgent ejecuta el auditor real en las rutas con salida auditable.
    if ruta == "llm":
        auditor_output = "aprobado" if resultado.aprobado else "rechazado"
        auditor_state = "ok" if resultado.aprobado else "rechazado"
    elif ruta == "rechazado":
        auditor_output, auditor_state = "salida rechazada por auditoría", "rechazado"
    else:
        auditor_output = f"No se emitió una salida auditable (ruta: {ruta})."
        auditor_state = "abstencion"
    _registrar("auditor", trace_id, auditor_output, auditor_state,
               modelo="AuditorAgent · reglas deterministas", db_path=db_path)

    agentes_registrados.extend(["curator", "auditor"])

    # 4. Deliberación si riesgo alto y quedan llamadas
    decision = "sin_deliberacion"
    if (analista.riesgo == "alto" and hay_llm
            and presupuesto_llm.llamadas < presupuesto_llm.max_llamadas):
        try:
            orquestador = OrquestadorDeliberacion(
                material=material,
                db_path=str(db_path) if db_path else None,
                curator_factory=lambda: CuratorAgent(
                    retriever, material=material, client=presupuesto_llm,
                    max_intentos=1,
                ),
            )
            deliberacion = orquestador.evaluar(analista)
            if deliberacion:
                decision = deliberacion.veredicto
        except Exception:
            log.exception("Falló la deliberación para el ciclo %s", trace_id)

    # 5. Planner → Executor
    plan = PlannerAgent(material=material).planificar(
        riesgo=analista.riesgo,
        motivo=analista.motivo_riesgo,
        salida=salida,
        trace_id=trace_id,
    )
    _registrar("planner", trace_id, plan.objetivo, "ok",
               modelo="PlannerAgent · allowlist determinista", db_path=db_path)

    resultado_executor = ExecutorAgent(db_path=db_path).ejecutar(plan)
    _registrar("executor", trace_id, str(resultado_executor.resumen), "ok",
               modelo="ExecutorAgent · allowlist local", db_path=db_path)

    plan_tareas = [t.tool for t in plan.tareas]
    agentes_registrados.extend(["planner", "executor"])

    # 6. Reporter: generate the actual daily report from persisted events.
    _ejecutar_reporter(trace_id, db_path, agentes_registrados)

    # Persistir contexto para reanudación
    salida_json = salida.model_dump_json() if salida else "{}"
    estados_tarea = resultado_executor.resumen.get("estados", {})
    ciclo_state = (
        "pendiente" if (estados_tarea.get("pendiente_aprobacion", 0)
                        or estados_tarea.get("error", 0))
        else "completado"
    )
    registrar_ciclo(trace_id, material, analista.riesgo, analista.motivo_riesgo,
                    salida_json, ciclo_state, path=db_path)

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
_scheduler_wakeup = threading.Event()
_scheduler_pending = False
_scheduler_interval = settings.ciclo_intervalo_segundos
_scheduler_stats = {
    "habilitado": False,
    "activo": False,
    "solicitado": False,
    "ciclos": 0,
    "ultimo_trace_id": None,
    "ultimo_riesgo": None,
    "ultimo_error": None,
}


def _scheduler_loop() -> None:
    global _scheduler_pending
    while not _scheduler_stop.is_set():
        # Run periodically even without a button request. Manual requests wake
        # this single worker and are coalesced while a cycle is executing.
        _scheduler_wakeup.wait(timeout=max(0.1, _scheduler_interval))
        if _scheduler_stop.is_set():
            break
        with _scheduler_lock:
            _scheduler_wakeup.clear()
            _scheduler_pending = False
        try:
            resultado = run_ciclo()
            with _scheduler_lock:
                _scheduler_stats["ciclos"] += 1
                _scheduler_stats["ultimo_trace_id"] = resultado["trace_id"]
                _scheduler_stats["ultimo_riesgo"] = resultado["riesgo"]
                _scheduler_stats["ultimo_error"] = None
        except Exception as exc:
            log.exception("Falló el ciclo automático")
            with _scheduler_lock:
                _scheduler_stats["ultimo_error"] = f"{type(exc).__name__}: {exc}"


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
        _scheduler_wakeup.clear()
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
        _scheduler_wakeup.set()
        _scheduler_stats["activo"] = False
        _scheduler_stats["habilitado"] = False
    if _scheduler_thread:
        _scheduler_thread.join(timeout=5)
        # Keep the reference while a cycle is still unwinding. Otherwise a
        # quick restart could create a second worker and overlap executions.
        if not _scheduler_thread.is_alive():
            _scheduler_thread = None


def solicitar_ciclo() -> None:
    """Solicita una ejecución inmediata del ciclo."""
    global _scheduler_pending
    with _scheduler_lock:
        _scheduler_pending = True
        _scheduler_stats["solicitado"] = True
        _scheduler_wakeup.set()


def estado_ciclo() -> dict:
    """Estado del scheduler para la demo."""
    with _scheduler_lock:
        return dict(_scheduler_stats)
