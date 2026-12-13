#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
Dashboard Flask para CuradorAI.
Panel de monitoreo en tiempo real con HTMX + Tailwind CSS.
"""

from __future__ import annotations

import sys
from datetime import datetime, timezone
from pathlib import Path

from flask import Flask, render_template, request, jsonify, Response

# Añadir el directorio raíz al path
BASE_DIR = Path(__file__).resolve().parent.parent
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

from app.services.dashboard import get_dashboard_service

# Servicios
dashboard_service = get_dashboard_service()

app = Flask(__name__)
app.config['TEMPLATES_AUTO_RELOAD'] = True


# ──────────────────────────────────────────────
# Filtros personalizados para Jinja2
# ──────────────────────────────────────────────

from app.utils.time import format_time_utc

@app.template_filter('format_time_utc')
def format_time_utc_filter(ts: str | None) -> str:
    return format_time_utc(ts)


# ──────────────────────────────────────────────
# Rutas principales
# ──────────────────────────────────────────────

@app.route("/")
def index():
    """Página principal del dashboard."""
    estado = dashboard_service.get_estado()
    return render_template("index.html", estado=estado, now=datetime.now(timezone.utc))


@app.route("/api/estado")
def api_estado():
    """Endpoint para actualización parcial del estado (HTMX)."""
    estado = dashboard_service.get_estado()
    return render_template("partials/estado_cards.html", estado=estado)


@app.route("/api/sensor-detalle")
def api_sensor_detalle():
    estado = dashboard_service.get_estado()
    sdata = estado.sensor.__dict__ if hasattr(estado.sensor, '__dict__') else {}
    # Añadir campos extra del estado original si existen
    if hasattr(estado, 'sensor') and hasattr(estado.sensor, 'ultima'):
        sdata['ultima'] = estado.sensor.ultima
    if hasattr(estado, 'sensor') and hasattr(estado.sensor, 'minutos_con_datos'):
        sdata['minutos_con_datos'] = estado.sensor.minutos_con_datos
    if hasattr(estado, 'sensor') and hasattr(estado.sensor, 'ventana_minutos'):
        sdata['ventana_minutos'] = estado.sensor.ventana_minutos
    if hasattr(estado, 'sensor') and hasattr(estado.sensor, 'huecos_minutos'):
        sdata['huecos_minutos'] = estado.sensor.huecos_minutos
    return render_template("partials/sensor_detalle.html", sdata=sdata)


@app.route("/eventos")
def eventos_page():
    """Página de eventos (o partial para HTMX)."""
    fecha = request.args.get("fecha", datetime.now(timezone.utc).strftime("%Y-%m-%d"))
    eventos = dashboard_service.get_eventos(fecha)
    ult = dashboard_service.get_ultimo_evento()
    return render_template("partials/eventos.html", eventos=eventos, fecha=fecha, ultimo_evento=ult)


@app.route("/consulta", methods=["GET", "POST"])
def consulta_page():
    """Página de consulta RAG."""
    resultado = None
    if request.method == "POST":
        pregunta = request.form.get("pregunta", "").strip()
        material = request.form.get("material", "papel")
        if pregunta:
            resultado = dashboard_service.consultar_rag(pregunta, material)
    return render_template("partials/consulta.html", resultado=resultado)


@app.route("/aprobaciones")
def aprobaciones_page():
    """Panel de aprobaciones HITL."""
    pendientes = dashboard_service.get_aprobaciones(estado="pendiente")
    historial = dashboard_service.get_aprobaciones(estado="aprobado")
    return render_template("partials/aprobaciones.html", pendientes=pendientes, historial=historial)


@app.route("/aprobar/<int:solicitud_id>/<decision>", methods=["POST"])
def aprobar_accion(solicitud_id: int, decision: str):
    """Aprobar o rechazar una solicitud."""
    if decision not in ("aprobado", "rechazado"):
        return jsonify({"error": "Decisión inválida"}), 400
    resultado = dashboard_service.aprobar(solicitud_id, decision)
    if "error" in resultado:
        return jsonify(resultado), 500
    # Recargar panel
    pendientes = dashboard_service.get_aprobaciones(estado="pendiente")
    historial = dashboard_service.get_aprobaciones(estado="aprobado")
    html = render_template("partials/aprobaciones_lista.html", pendientes=pendientes, historial=historial)
    return Response(html, mimetype="text/html")


@app.route("/metricas")
def metricas_page():
    """Página de métricas y datos."""
    resumen = dashboard_service.get_resumen_base()
    ultima = dashboard_service.get_ultima_medicion()
    perfiles = dashboard_service.get_perfiles_material()
    return render_template("partials/metricas.html", resumen=resumen, ultima=ultima, perfiles=perfiles)


@app.route("/eventos-dia", methods=["POST"])
def eventos_dia():
    """Cargar eventos de un día específico."""
    fecha = request.form.get("fecha", datetime.now(timezone.utc).strftime("%Y-%m-%d"))
    eventos = dashboard_service.get_eventos(fecha)
    return render_template("partials/eventos_tabla.html", eventos=eventos, fecha=fecha)


# ──────────────────────────────────────────────
# Health check
# ──────────────────────────────────────────────

@app.route("/health")
def health():
    return jsonify({"status": "ok", "service": "curador-dashboard"})


# ──────────────────────────────────────────────
# Context processors
# ──────────────────────────────────────────────

@app.context_processor
def inject_now():
    return {'now': datetime.now(timezone.utc)}


# ──────────────────────────────────────────────
# Main
# ──────────────────────────────────────────────

if __name__ == "__main__":
    # Asegurar que las tablas existan
    dashboard_service.initialize_db()
    app.run(host="127.0.0.1", port=5000, debug=True)