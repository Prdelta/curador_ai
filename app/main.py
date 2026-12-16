"""Punto de entrada de la API de CuradorAI.

Expone los endpoints definidos en la Sección 5.3 del plan (CuradorAI_PLAN.md).
Extiende el panel actual del proyecto base `conservacion_esp32`.

La API NO se inicia automáticamente; se arranca con `python -m app.main`.
"""

from __future__ import annotations

from dataclasses import asdict
from datetime import datetime, timedelta, timezone
import json
import threading
from time import perf_counter
from typing import Literal
import uuid

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
from pydantic import Field as PydanticField

from app.config import settings
from app.db import (
    EVENT_AGENTE,
    SEVERIDAD_INFO,
    inicializar_tablas,
    listar_aprobaciones,
    leer_eventos_del_dia,
    leer_ultimo_evento,
    registrar_ejecucion_agente,
    registrar_evento,
    resolver_aprobacion,
    leer_ultima_deliberacion,
    leer_deliberaciones,
)
from app.simulation import (
    start_simulator,
    simulator_status,
    activar_riesgo,
    estado_riesgo,
)
from app.orchestrator.ciclo import (
    reanudar_aprobaciones,
    start_scheduler,
    stop_scheduler,
    solicitar_ciclo,
    estado_ciclo,
)

app = FastAPI(title="CuradorAI", version="0.2.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://127.0.0.1:*", "http://localhost:*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


class ConsultaRequest(BaseModel):
    pregunta: str
    material: str = "papel"
    trace_id: str | None = None
    datos_sensor: dict | None = None


class AprobacionRequest(BaseModel):
    solicitud_id: int
    decision: Literal["aprobado", "rechazado"]
    por: str = "usuario"


class SimulacionRequest(BaseModel):
    active: bool


class DemoRiesgoRequest(BaseModel):
    segundos: int | None = PydanticField(default=None, ge=1, le=300)


@app.get("/health")
def health():
    """Comprobación rápida de que la API está viva."""
    return {"status": "ok", "service": "curador-ai"}


@app.get("/api/curador/simulacion")
def simulacion_estado():
    from app.simulation import simulator_status
    return simulator_status()


@app.post("/api/curador/simulacion")
def simulacion_control(body: SimulacionRequest):
    from app.simulation import start_simulator, stop_simulator
    return start_simulator() if body.active else stop_simulator()


@app.on_event("startup")
def iniciar_scheduler_al_arrancar_api():
    # Resume already approved HITL tasks before starting new periodic cycles.
    if settings.base_db_path.exists():
        inicializar_tablas(settings.base_db_path)
    reanudar_aprobaciones()
    if settings.ciclo_habilitado:
        start_scheduler()


@app.on_event("shutdown")
def detener_simulador_y_scheduler_al_cerrar_api():
    from app.simulation import stop_simulator
    stop_simulator()
    stop_scheduler()


@app.get("/api/curador/estado")
def curador_estado():
    """Ejecuta el camino rápido y enlaza Sensor + Analista con una traza."""
    from app.agents.analyst import AnalystAgent
    from app.agents.sensor import SensorAgent

    trace_id = str(uuid.uuid4())
    inicio_sensor = perf_counter()
    sensor = SensorAgent().ejecutar()
    sensor_ms = int((perf_counter() - inicio_sensor) * 1000)
    sensor_payload = asdict(sensor)
    try:
        registrar_ejecucion_agente(
            trace_id=trace_id,
            agente="sensor",
            input_hash=str(sensor.filas),
            output=json.dumps(sensor_payload, ensure_ascii=False, default=str),
            tokens=None,
            latency_ms=sensor_ms,
            modelo="SQLite · ventana de mediciones",
            estado="ok" if sensor.estado == "ok" else sensor.estado,
        )
        registrar_evento(
            tipo=EVENT_AGENTE,
            severidad=SEVERIDAD_INFO,
            agente="sensor",
            payload=json.dumps({"estado": sensor.estado, "filas": sensor.filas,
                                "minutos_con_datos": sensor.minutos_con_datos}, ensure_ascii=False),
            trace_id=trace_id,
        )
    except FileNotFoundError:
        pass

    analista = AnalystAgent(trace_id=trace_id).ejecutar()
    try:
        registrar_evento(
            tipo=EVENT_AGENTE,
            severidad=SEVERIDAD_INFO,
            agente="analyst",
            payload=json.dumps({"riesgo": analista.riesgo,
                                "motivo": analista.motivo_riesgo}, ensure_ascii=False),
            trace_id=trace_id,
        )
    except FileNotFoundError:
        pass
    return {
        "sensor": asdict(sensor),
        "riesgo": analista.riesgo,
        "motivo": analista.motivo_riesgo,
        "ultimo_evento": leer_ultimo_evento(),
        "trace_id": trace_id,
        "deliberacion": leer_ultima_deliberacion(),
    }


@app.get("/api/curador/ultimo_evento")
def curador_ultimo_evento():
    """Último evento registrado, para el timeline del dashboard."""
    return leer_ultimo_evento() or {}


@app.post("/api/curador/consulta")
def curador_consulta(body: ConsultaRequest):
    """Pregunta + respuesta con citas (RAG + Curador + Auditor)."""
    from app.agents.curator import CuratorAgent
    from app.rag.embeddings import Embedder
    from app.rag.retriever import Retriever
    from app.rag.store import VectorStore

    store = VectorStore(settings.vectorstore_dir)
    if store.tamano() == 0:
        raise HTTPException(
            status_code=503,
            detail="El vector store está vacío: ejecuta scripts/ingest.py con los PDFs reales.",
        )
    retriever = Retriever(store, Embedder(settings.embedding_model))
    curador = CuratorAgent(retriever, material=body.material)
    started = perf_counter()
    resultado = curador.consultar(body.pregunta, datos_sensor=body.datos_sensor)
    response = resultado.to_dict()
    if resultado.ruta == "sin_servidor":
        response["error"] = (
            "El modelo local está desconectado; el Curador se abstuvo de responder sin evidencia."
        )
    trace_id = body.trace_id
    if trace_id:
        estado_curador = {
            "llm": "ok", "rechazado": "rechazado", "sin_servidor": "contingencia",
            "invalido": "invalido", "negativa": "abstencion",
        }.get(resultado.ruta, resultado.ruta or "ok")
        try:
            registrar_ejecucion_agente(
                trace_id=trace_id,
                agente="curator",
                input_hash=str(hash(body.pregunta)),
                output=json.dumps({"ruta": resultado.ruta,
                                   "summary": resultado.salida.summary,
                                   "aprobado": resultado.aprobado}, ensure_ascii=False),
                tokens=None,
                latency_ms=int((perf_counter() - started) * 1000),
                modelo=settings.ollama_model if resultado.ruta in ("llm", "rechazado", "sin_servidor", "invalido") else "RAG local",
                estado=estado_curador,
            )
            registrar_evento(
                tipo=EVENT_AGENTE, severidad=SEVERIDAD_INFO, agente="curator",
                payload=json.dumps({"ruta": resultado.ruta, "estado": estado_curador}, ensure_ascii=False),
                trace_id=trace_id,
            )
            if resultado.ruta in ("llm", "rechazado"):
                registrar_ejecucion_agente(
                    trace_id=trace_id,
                    agente="auditor",
                    input_hash=str(hash(body.pregunta)),
                    output=json.dumps({"aprobado": resultado.aprobado,
                                       "motivos": resultado.motivos_auditoria}, ensure_ascii=False),
                    tokens=None,
                    latency_ms=None,
                    modelo="AuditorAgent · reglas deterministas",
                    estado="ok" if resultado.aprobado else "rechazado",
                )
                registrar_evento(
                    tipo=EVENT_AGENTE, severidad=SEVERIDAD_INFO, agente="auditor",
                    payload=json.dumps({"aprobado": resultado.aprobado}, ensure_ascii=False),
                    trace_id=trace_id,
                )
        except FileNotFoundError:
            pass
        response["trace_id"] = trace_id
    return response


@app.get("/api/curador/informes")
def curador_informes():
    """Lista de informes generados."""
    directorio = settings.reports_dir
    if not directorio.exists():
        return {"informes": []}
    return {"informes": [str(p.name) for p in sorted(directorio.glob("*.md"))]}


@app.get("/api/curador/eventos")
def curador_eventos(fecha: str | None = None):
    """Eventos del día (para el informe y la timeline)."""
    return {"eventos": leer_eventos_del_dia(fecha)}


@app.post("/api/curador/aprobar")
def curador_aprobar(body: AprobacionRequest):
    """Aprueba o rechaza una acción propuesta (Human-in-the-loop)."""
    try:
        actualizado = resolver_aprobacion(
            body.solicitud_id, body.decision, body.por
        )
    except FileNotFoundError:
        raise HTTPException(status_code=503, detail="Base de datos no disponible.")
    if not actualizado:
        raise HTTPException(
            status_code=404,
            detail="Solicitud no encontrada o ya resuelta.",
        )
    reanudar_aprobaciones()
    return {
        "solicitud_id": body.solicitud_id,
        "decision": body.decision,
        "por": body.por,
        "ok": True,
    }


@app.get("/api/curador/aprobaciones")
def curador_aprobaciones(estado: str | None = None):
    """Lista de solicitudes de aprobación."""
    return {"aprobaciones": listar_aprobaciones(estado)}


@app.get("/api/curador/metricas")
def curador_metricas():
    """Últimas métricas guardadas del set dorado."""
    archivos = sorted(settings.golden_set_dir.glob("results_*.json"))
    if not archivos:
        return {"exactitud": None, "citas_correctas": None}
    import json

    datos = json.loads(archivos[-1].read_text(encoding="utf-8"))
    return {"archivo": archivos[-1].name, "resultado": datos}


@app.get("/api/curador/deliberacion")
def curador_deliberacion(trace_id: str | None = None):
    """Última deliberación agrupada por trace_id, o filtrada por trace_id."""
    try:
        if trace_id:
            deliberaciones = leer_deliberaciones(trace_id=trace_id)
            if not deliberaciones:
                return None
            return {
                "trace_id": trace_id,
                "rondas": [
                    {
                        "agente": d["agente"],
                        "posicion": d["posicion"],
                        "veredicto": d["veredicto"],
                    }
                    for d in deliberaciones
                ],
                "veredicto": deliberaciones[-1]["veredicto"] if deliberaciones else None,
            }
        else:
            return leer_ultima_deliberacion()
    except FileNotFoundError:
        return None


@app.post("/api/curador/demo/riesgo")
def demo_riesgo(body: DemoRiesgoRequest):
    """Inyecta riesgo durante N segundos (arranca el simulador si está detenido)."""
    segundos = body.segundos or settings.demo_riesgo_segundos
    if not simulator_status().get("active"):
        start_simulator()
    ventana = activar_riesgo(segundos)
    # Predictor intentionally evaluates completed minutes. Schedule an extra
    # cycle after the minute containing the final injected sample is complete.
    fin = datetime.fromisoformat(ventana["until"])
    ahora = datetime.now(timezone.utc)
    siguiente_minuto = fin.replace(second=0, microsecond=0) + timedelta(minutes=1)
    delay = max(0.1, (siguiente_minuto - ahora).total_seconds() + 1.0)
    timer = threading.Timer(delay, solicitar_ciclo)
    timer.daemon = True
    timer.start()
    return {
        "ok": True,
        "segundos": segundos,
        "ciclo_programado": settings.ciclo_habilitado,
        "evaluacion_despues_de_minuto_completo": True,
    }


@app.get("/api/curador/demo/riesgo")
def demo_riesgo_estado():
    """Estado de la ventana de riesgo activa."""
    return estado_riesgo()


@app.get("/api/curador/ciclo")
def curador_ciclo():
    """Estado del scheduler del ciclo automático."""
    return estado_ciclo()


@app.get("/api/curador/agentes")
def curador_agentes():
    """Estado y timeline de agentes."""
    return {
        "agentes": [
            {"nombre": "sensor", "tipo": "determinista", "estado": "activo"},
            {"nombre": "analyst", "tipo": "ml", "estado": "activo"},
            {"nombre": "curator", "tipo": "llm + rag", "estado": "activo"},
            {"nombre": "auditor", "tipo": "reglas", "estado": "activo"},
            {"nombre": "planner", "tipo": "determinista", "estado": "activo"},
            {"nombre": "executor", "tipo": "allowlist", "estado": "activo"},
        ]
    }


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host=settings.api_host, port=settings.api_port, log_level="info")
