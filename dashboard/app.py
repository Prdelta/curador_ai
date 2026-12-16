#!/usr/bin/env python
"""Dashboard Flask local para supervisar CuradorAI."""

from __future__ import annotations

import json
import logging
from dataclasses import asdict
from datetime import datetime, timezone
from pathlib import Path
from urllib.error import URLError
from urllib.request import urlopen

from flask import Flask, flash, jsonify, redirect, render_template, request, url_for

BASE_DIR = Path(__file__).resolve().parent.parent
import sys

if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

from app.config import settings
from app.agents.sensor import SensorAgent
from app.db import leer_ejecuciones_agente, leer_eventos_del_dia, listar_aprobaciones
from app.services.dashboard import get_dashboard_service

logging.basicConfig(level=logging.INFO)
log = logging.getLogger("curador.dashboard")
dashboard_service = get_dashboard_service()

app = Flask(__name__)
app.config.update(SECRET_KEY="curadorai-local-dashboard", TEMPLATES_AUTO_RELOAD=True)

AGENT_FLOW = [
    {"key": "sensor", "name": "Sensor", "kind": "Entrada", "detail": "Valida mediciones y huecos"},
    {"key": "analyst", "name": "Analista", "kind": "ML local", "detail": "Pronóstico y riesgo por material"},
    {"key": "curator", "name": "Curador", "kind": "RAG + LLM", "detail": "Consulta fuentes y prepara respuesta"},
    {"key": "auditor", "name": "Auditor", "kind": "Reglas", "detail": "Revisa evidencia y consistencia"},
    {"key": "planner", "name": "Planificador", "kind": "Acciones", "detail": "Prioriza tareas permitidas"},
    {"key": "executor", "name": "Ejecutor", "kind": "Allowlist", "detail": "Ejecuta tareas autorizadas"},
    {"key": "human", "name": "Supervisión humana", "kind": "HITL", "detail": "Aprueba antes de actuar"},
    {"key": "reporter", "name": "Reportero", "kind": "Trazabilidad", "detail": "Registra eventos e informes"},
]


def get_llm_status() -> dict:
    """Consulta la API local de Ollama; nunca se conecta a un servicio remoto."""
    endpoint = settings.ollama_base_url.rstrip("/")
    try:
        with urlopen(f"{endpoint}/api/tags", timeout=1.5) as response:
            payload = json.loads(response.read().decode("utf-8"))
        models = payload.get("models", [])
        names = [item.get("name", "") for item in models]
        loaded = settings.ollama_model in names
        return {"online": True, "label": "En línea", "model": settings.ollama_model,
                "model_ready": loaded, "endpoint": endpoint,
                "available_models": names,
                "detail": "Ollama local responde y el modelo configurado está disponible."
                if loaded else f"Ollama activo; falta descargar {settings.ollama_model}."}
    except (OSError, URLError, TimeoutError, ValueError, KeyError) as exc:
        log.debug("Ollama no disponible: %s", exc)
        return {"online": False, "label": "Desconectado", "model": settings.ollama_model,
                "model_ready": False, "endpoint": endpoint, "detail": "Inicia Ollama para habilitar consultas generativas."}


def _as_dict(value) -> dict:
    if isinstance(value, dict):
        return value
    if hasattr(value, "__dict__"):
        return dict(value.__dict__)
    return {}


def _snapshot(estado_override=None) -> dict:
    # A page refresh must not launch Sensor + Analyst inference through the API.
    # Read the latest sensor window and persisted agent trace locally instead.
    summary = dashboard_service.get_resumen_base()
    ultima = dashboard_service.get_ultima_medicion() or {}
    if estado_override is not None:
        estado = estado_override
        sensor = _as_dict(getattr(estado, "sensor", {}))
        trace_id = getattr(estado, "trace_id", None)
        risk = getattr(estado, "riesgo", "desconocido")
        risk_reason = getattr(estado, "motivo", "")
        runs = leer_ejecuciones_agente(trace_id=trace_id, limite=50) if trace_id else []
    else:
        try:
            sensor = asdict(SensorAgent().ejecutar())
        except Exception:
            log.exception("No se pudo calcular el estado local del sensor")
            sensor = {"estado": "sin_datos", "filas": summary.get("filas", 0),
                      "ultima": ultima, "fuente": ultima.get("source"),
                      "ventana_minutos": 60, "minutos_con_datos": 0,
                      "huecos_minutos": []}
        recent_runs = leer_ejecuciones_agente(limite=50)
        trace_id = recent_runs[0].get("trace_id") if recent_runs else None
        runs = [run for run in recent_runs if run.get("trace_id") == trace_id] if trace_id else []
        analyst_run = next((run for run in runs if run.get("agent") == "analyst"), None)
        risk = (analyst_run.get("output") or "desconocido") if analyst_run else "desconocido"
        risk_reason = "Última evaluación guardada" if analyst_run else "Sin evaluación registrada"
    runs.reverse()
    run_by_agent = {run["agent"]: run for run in runs}
    llm = get_llm_status()
    try:
        pending = listar_aprobaciones(estado="pendiente")
        approved = listar_aprobaciones(estado="aprobado")
        events = list(reversed(leer_eventos_del_dia()))
    except Exception:
        log.exception("No se pudo completar el resumen de eventos/aprobaciones")
        pending, approved, events = [], [], []

    sensor_state = sensor.get("estado", "sin_datos")
    return {
        "now": datetime.now(timezone.utc),
        "sensor": sensor,
        "ultima": ultima,
        "summary": summary,
        "risk": risk,
        "risk_reason": risk_reason,
        "trace_id": trace_id,
        "runs": runs,
        "run_count": len(run_by_agent),
        "llm": llm,
        "simulation": dashboard_service.api.simulacion_estado(),
        "api_online": dashboard_service.api.health_check(),
        "pending": pending,
        "approved": approved,
        "events": events,
        "profiles": dashboard_service.get_perfiles_material(),
        "vector": _vector_stats(),
        "flow": [dict(item,
                      state=_flow_state(item["key"], sensor_state, llm, pending,
                                        risk, run_by_agent),
                      execution=run_by_agent.get(item["key"]),
                      result=_run_summary(run_by_agent.get(item["key"])))
                 for item in AGENT_FLOW],
        "data_period": {"first": summary.get("primera"), "last": summary.get("ultima")},
    }


def _flow_state(key: str, sensor_state: str, llm: dict, pending: list,
                risk: str, runs: dict) -> str:
    run = runs.get(key)
    if run:
        status = run.get("status", "ok")
        if status == "ok":
            return "Ejecutado · OK"
        if status in ("caducado", "sin_datos"):
            return f"Ejecutado · {status.replace('_', ' ')}"
        if status == "contingencia":
            return "Ejecutado · contingencia"
        if status == "abstencion":
            return "Ejecutado · abstención"
        return f"Ejecutado · {status}"
    if key == "sensor":
        return "Sin ejecución registrada"
    if key == "analyst":
        return "Esperando sensor" if sensor_state != "ok" else "No ejecutado en esta traza"
    if key == "curator":
        if risk == "bajo":
            return "Condicional · riesgo bajo"
        return "Requiere Ollama" if not llm["online"] or not llm.get("model_ready") else "Pendiente de consulta"
    if key == "auditor":
        curator_run = runs.get("curator")
        if curator_run:
            try:
                curator_route = json.loads(curator_run.get("output") or "{}").get("ruta")
            except ValueError:
                curator_route = None
            if curator_route not in ("llm", "rechazado"):
                return f"No ejecutado · ruta {curator_route or 'sin auditoría'}"
        return "Se ejecuta tras respuesta del Curador"
    if key == "planner":
        return "Condicional · riesgo medio/alto"
    if key == "executor":
        return "Condicional · plan autorizado"
    if key == "human":
        return f"{len(pending)} pendiente(s)" if pending else "En espera de acción sensible"
    return "Evento de cierre aún no registrado"


def _run_summary(run: dict | None) -> str:
    if not run:
        return ""
    raw = run.get("output") or ""
    try:
        value = json.loads(raw)
        if run.get("agent") == "sensor":
            return f"{value.get('estado', 'estado?')} · {value.get('filas', 0):,} filas · {value.get('minutos_con_datos', 0)} min válidos".replace(",", ".")
        if run.get("agent") == "curator":
            return f"ruta: {value.get('ruta', '—')} · {value.get('summary', 'respuesta procesada')}"[:140]
        if run.get("agent") == "auditor":
            return "salida aprobada" if value.get("aprobado") else "salida rechazada"
    except (ValueError, AttributeError):
        pass
    if run.get("agent") == "analyst":
        return f"riesgo: {raw}"
    return raw[:110]


def _vector_stats() -> dict:
    chunks_file = settings.vectorstore_dir / "chunks.json"
    chunks = 0
    if chunks_file.exists():
        try:
            payload = json.loads(chunks_file.read_text(encoding="utf-8"))
            chunks = len(payload) if isinstance(payload, list) else len(payload.get("chunks", []))
        except (OSError, ValueError, AttributeError):
            chunks = 0
    docs = len(list(settings.documents_dir.glob("*.pdf"))) if settings.documents_dir.exists() else 0
    return {"chunks": chunks, "documents": docs, "embedding": settings.embedding_model.split("/")[-1]}


@app.template_filter("pretty_time")
def pretty_time(value):
    if not value:
        return "Sin registro"
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        return parsed.astimezone().strftime("%d %b %Y · %H:%M")
    except (ValueError, TypeError):
        return str(value)


@app.route("/")
def index():
    panel = request.args.get("panel", "resumen")
    if panel == "asistente":
        return redirect(url_for("index", panel="flujo", _anchor="asistente"))
    if panel not in {"resumen", "flujo", "asistente", "supervision", "eventos", "datos"}:
        panel = "resumen"
    try:
        context = _snapshot()
    except Exception as exc:
        log.exception("Error construyendo el panel")
        try:
            simulation = dashboard_service.api.simulacion_estado()
        except Exception:
            simulation = {"active": False, "sent": 0, "source": "serial:simulado", "interval_seconds": 2}
        context = {"error": str(exc), "now": datetime.now(timezone.utc), "panel": panel, "sensor": {},
                   "ultima": {}, "summary": {}, "risk": "desconocido", "risk_reason": "",
                   "llm": get_llm_status(), "api_online": False, "pending": [], "approved": [],
                   "events": [], "profiles": [], "simulation": simulation,
                   "vector": _vector_stats(), "flow": AGENT_FLOW,
                   "data_period": {}}
    try:
        return render_template("index.html", **context, panel=panel, query_result=None)
    except Exception as exc:
        log.exception("Error renderizando dashboard CuradorAI")
        return f"Error renderizando dashboard: {type(exc).__name__}: {exc}", 500


@app.route("/consulta", methods=["POST"])
def consulta():
    pregunta = request.form.get("pregunta", "").strip()
    material = request.form.get("material", "papel").strip().lower()
    if not pregunta:
        flash("Escribe una pregunta para iniciar la consulta.", "warning")
        return redirect(url_for("index", panel="flujo", _anchor="asistente"))
    estado = dashboard_service.get_estado()
    sensor = _as_dict(getattr(estado, "sensor", {}))
    datos_sensor = {
        "estado": sensor.get("estado"),
        "ultima": sensor.get("ultima"),
        "riesgo": getattr(estado, "riesgo", "desconocido"),
        "motivo": getattr(estado, "motivo", ""),
    }
    result = dashboard_service.consultar_rag(
        pregunta, material, getattr(estado, "trace_id", None), datos_sensor
    )
    return render_template("index.html", **_snapshot(estado), panel="flujo", query_result=result,
                           query_text=pregunta, selected_material=material)


@app.route("/ciclo", methods=["POST"])
def ejecutar_ciclo():
    """Ejecuta una pasada real Sensor -> Analista y muestra su traza."""
    estado = dashboard_service.get_estado()
    trace_id = getattr(estado, "trace_id", None)
    flash(f"Ciclo ejecutado{f' · traza {trace_id}' if trace_id else ''}.", "success")
    return redirect(url_for("index", panel="flujo"))


@app.route("/simulacion", methods=["GET", "POST"])
def controlar_simulacion():
    if request.method == "GET":
        flash("Usa el botón del panel para activar o detener la simulación.", "warning")
        return redirect(url_for("index", panel="resumen", _anchor="simulacion"))
    active = request.form.get("active") == "true"
    result = dashboard_service.api.simulacion_control(active)
    if result.get("error"):
        flash(f"No se pudo cambiar el simulador: {result['error']}", "error")
    else:
        action = "activada" if result.get("active") else "detenida"
        flash(f"Telemetría simulada {action}. Se identifica como serial:simulado.", "success")
    return redirect(url_for("index", panel="resumen", _anchor="simulacion"))


@app.route("/demo-riesgo", methods=["POST"])
def inyectar_riesgo_demo():
    """Inyecta 15s de riesgo real para la demo (arranca simulador si hace falta)."""
    result = dashboard_service.api.demo_riesgo(15)
    if result.get("error"):
        flash(f"No se pudo inyectar riesgo: {result['error']}", "error")
    elif not result.get("ciclo_programado", True):
        flash("Riesgo inyectado (15 s), pero el ciclo automático está deshabilitado en la configuración.", "warning")
    else:
        flash("Riesgo inyectado (15 s). Se evaluará al cerrar el minuto de lecturas.", "success")
    return redirect(url_for("index", panel="resumen", _anchor="simulacion"))


@app.route("/aprobar/<int:solicitud_id>/<decision>", methods=["POST"])
def aprobar(solicitud_id: int, decision: str):
    if decision not in ("aprobado", "rechazado"):
        flash("Decisión no válida.", "error")
        return redirect(url_for("index", panel="supervision", _anchor="aprobaciones"))
    result = dashboard_service.aprobar(solicitud_id, decision, "Supervisión humana")
    flash(result.get("error", f"Solicitud {solicitud_id}: {decision}."),
          "error" if result.get("error") else "success")
    return redirect(url_for("index", panel="supervision", _anchor="aprobaciones"))


@app.route("/api/live")
def api_live():
    snap = _snapshot()
    return jsonify({"api_online": snap["api_online"], "llm": snap["llm"],
                    "risk": snap["risk"], "sensor": snap["sensor"],
                    "risk_reason": snap["risk_reason"],
                    "ultima": snap["ultima"], "summary": snap["summary"],
                    "pending": len(snap["pending"]),
                    "updated": snap["now"].isoformat()})


@app.route("/api/llm")
def api_llm():
    return jsonify(get_llm_status())


@app.route("/health")
def health():
    return jsonify({"status": "ok", "service": "curador-dashboard"})


if __name__ == "__main__":
    dashboard_service.initialize_db()
    app.run(host="127.0.0.1", port=8501, debug=False)
