"""Dashboard web de monitoreo para CuradorAI.

Muestra el funcionamiento real del sistema multiagente en tiempo real:
- Estado de sensores y análisis
- Eventos registrados
- Consultas RAG con citas obligatorias
- Panel de aprobación HITL
- Métricas del sistema
"""

from __future__ import annotations

import json
import threading
import time
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import streamlit as st
import pandas as pd

from starlette.testclient import TestClient

from app.config import settings
from app.db import (
    inicializar_tablas,
    leer_ultima_medicion,
    leer_ultimo_evento,
    leer_eventos_del_dia,
    resumen_base,
)
from app.main import app

client = TestClient(app)

st.set_page_config(page_title="CuradorAI — Monitoreo", page_icon="🧠", layout="wide")

# --- Helpers ---
DB_PATH = settings.base_db_path

def safe_json_loads(text: str, default=None):
    try:
        return json.loads(text)
    except Exception:
        return default

def format_time_utc(ts: str | None) -> str:
    if not ts:
        return "N/A"
    try:
        dt = datetime.fromisoformat(ts.replace("Z", "+00:00"))
        return dt.strftime("%Y-%m-%d %H:%M:%S UTC")
    except Exception:
        return ts

# --- Título ---
st.title("🧠 CuradorAI — Panel de Monitoreo en Tiempo Real")
st.caption("Sistema multiagente de conservación preventiva • Datos de Puno (simulados)")

# --- Layout lateral ---
with st.sidebar:
    st.header("⚙️ Controles")
    if st.button("🔄 Actualizar datos", help="Refrescar información desde la base"):
        st.rerun()
    st.markdown("---")
    st.header("📊 Sistema")
    st.write(f"**Agentes activos:** 7")
    st.write(f"**Fuente de datos:** SQLite `mediciones.sqlite3`")
    st.write(f"**Vector store:** 475 chunks · 5 PDFs reales")
    st.write(f"**Modelo LLM:** Qwen2.5-Coder-7B (local, sin servidor)")
    modo = st.radio("Modo operativa", ["Rápido (sin LLM)", "Deliberación (con auditoría)"],
                    index=0, help="Selecciona el modo de funcionamiento del Curador")
    st.caption("Nota: Sin `llama-server` corriendo, el Curador devuelve respuestas deterministas.")

# --- Pestañas principales ---
tab1, tab2, tab3, tab4, tab5 = st.tabs([
    "🔍 Estado del Sistema",
    "📡 Eventos en Vivo",
    "💬 Consulta RAG",
    "⚖️ Aprobaciones HITL",
    "📈 Métricas y Datos"
])

# --- Pestaña 1: Estado del Sistema ---
with tab1:
    st.subheader("Estado Actual del Curador")
    col1, col2, col3 = st.columns(3)

    try:
        r = client.get("/api/curador/estado")
        estado = r.json()
    except Exception as e:
        st.error(f"No se pudo conectar con la API: {e}")
        estado = {}

    with col1:
        s = estado.get("sensor", {})
        st.metric("Sensor estado", s.get("estado", "desconocido"))
        st.caption(f"Filas: {s.get('filas', 0)} | Fuente: {s.get('fuente', 'N/A')}")

    with col2:
        riesg = estado.get("riesgo", "desconocido")
        st.metric("Nivel de Riesgo", riesg.capitalize())
        motivo = estado.get("motivo", "")
        st.caption(motivo)

    with col3:
        st.write("Último evento")
        evt = estado.get("ultimo_evento", {})
        if evt:
            st.caption(f"{evt.get('agent', '?')}: {evt.get('payload', {}).get('estado', '?')}")
        else:
            st.caption("Ningún evento registrado")

    st.markdown("---")
    st.subheader("Detalle del Sensor")
    try:
        sensor_r = client.get("/api/curador/estado")
        sdata = sensor_r.json().get("sensor", {})
        st.write(f"**Estado:** {sdata.get('estado')}")
        st.write(f"**Última medición:** T={sdata.get('ultima', {}).get('temperature_c', '?')} °C, "
                 f"HR={sdata.get('ultima', {}).get('humidity_pct', '?')} %")
        st.write(f"**Minutos con datos:** {sdata.get('minutos_con_datos', '?')}/{sdata.get('ventana_minutos', '?')}")
        if sdata.get('huecos_minutos'):
            st.warning(f"{len(sdata['huecos_minutos'])} minutos con huecos de datos detectados")
        else:
            st.success("No hay huecos de datos en la ventana actual")
    except Exception as e:
        st.error(f"Error al leer sensor: {e}")

# --- Pestaña 2: Eventos en Vivo ---
with tab2:
    st.subheader("Eventos Registrados")
    fecha = st.text_input("Fecha (YYYY-MM-DD)", value=datetime.now(timezone.utc).strftime("%Y-%m-%d"))
    if st.button("Cargar eventos"):
        try:
            ev_r = client.get("/api/curador/eventos", params={"fecha": fecha})
            eventos = ev_r.json().get("eventos", [])
            if eventos:
                df = pd.DataFrame(eventos)
                st.dataframe(df[["id", "type", "agent", "severity", "timestamp_utc", "trace_id"]],
                             column_config={
                                 "timestamp_utc": st.column_config.DatetimeColumn("Timestamp", format="HH:MM:SS"),
                                 "trace_id": st.column_config.TextColumn("Trace ID"),
                             }, height=400)
            else:
                st.info("No hay eventos registrados para esa fecha.")
        except Exception as e:
            st.error(f"Error al cargar eventos: {e}")

    st.markdown("---")
    st.caption("Último evento del día")
    try:
        ult = client.get("/api/curador/ultimo_evento")
        st.json(ult.json() if hasattr(ult, 'json') else ult)
    except Exception:
        st.write("Sin datos disponibles")

# --- Pestaña 3: Consulta RAG ---
with tab3:
    st.subheader("💬 Consulta con Citas RAG")
    pregunta = st.text_input("¿Qué quieres preguntar sobre conservación preventiva?",
                             placeholder="Ej: ¿Cuál es el rango de HR recomendado para papel?")
    material = st.selectbox("Material", ["papel", "madera", "metal", "textil", "fotografía",
                                          "pergamino", "cuero"], index=0)

    if st.button("Enviar pregunta") and pregunta:
        with st.spinner("Procesando consulta..."):
            try:
                body = {"pregunta": pregunta, "material": material}
                r = client.post("/api/curador/consulta", json=body)
                if r.status_code == 200:
                    data = r.json()
                    salida = data.get("salida", {})
                    st.success("✅ Respuesta generada")

                    # Mostrar nivel de riesgo
                    st.markdown(f"**Nivel de riesgo:** {salida.get('risk_level', 'N/A').capitalize()}")

                    # Mostrar resumen
                    st.markdown(f"**Resumen:** {salida.get('summary', 'N/A')}")

                    # Citas
                    st.markdown("**📋 Citas obligatorias:**")
                    evidencia = salida.get("evidence", [])
                    if evidencia:
                        for i, cite in enumerate(evidence, 1):
                            with st.expander(f"Cita #{i} — Fuente: {cite.get('source', '?')} Página: {cite.get('page', '?')}"):
                                st.write(f"**Cita:** {cite.get('quote', 'N/A')}")
                                st.caption(f"Score/confianza implicado en la recuperación")
                    else:
                        st.info("No hay evidencia citada en esta respuesta.")

                    # Recomendaciones
                    recs = salida.get("recommendations", [])
                    if recs:
                        st.markdown("**💡 Recomendaciones:**")
                        for rec in recs:
                            st.write(f"- **Acción:** {rec.get('action', 'N/A')}")
                            st.write(f"  **Prioridad:** {rec.get('priority', 'N/A')}")
                            st.write(f"  **Plazo:** {rec.get('deadline', 'N/A')}")
                            if rec.get('requires_human'):
                                st.caption("⚠️ Requiere aprobación humana")
                    else:
                        st.info("No hay recomendaciones para este caso.")

                    # Metadatos
                    colA, colB = st.columns(2)
                    with colA:
                        st.info(f"🎯 **Confianza:** {salida.get('confidence', 0):.2f}")
                    with colB:
                        st.info(f"👤 **Requiere humano:** {salida.get('needs_human', False)}")

                    # Auditoría
                    st.caption(f"📝 **Ruta:** {data.get('ruta', 'N/A')}")
                    st.caption(f"📝 **Aprobado:** {data.get('aprobado', False)}")
                    if data.get('motivos_auditoria'):
                        st.caption(f"🔍 **Motivos auditoría:** {'; '.join(data['motivos_auditoria'])}")

                else:
                    st.error(f"Error {r.status_code} en la API: {r.text}")
            except Exception as e:
                st.error(f"Excepción al consultar: {e}")

    st.markdown("---")
    st.caption("Ejemplos de preguntas rápidas:")
    if st.button("¿Rango HR para papel?"):
        st.session_state["predefinida"] = "¿Cuál es el rango de HR recomendado para papel?"
    if st.button("¿Rango HR para madera?"):
        st.session_state["predefinida"] = "¿Cuál es el rango de HR recomendado para madera?"
    if "predefinida" in st.session_state:
        st.session_state["pregunta"] = st.session_state["predefinida"]
        del st.session_state["predefinida"]

# --- Pestaña 4: Aprobaciones HITL ---
with tab4:
    st.subheader("⚖️ Panel de Aprobaciones Human-in-the-Loop")

    # Solicitudes pendientes
    st.markdown("**Solicitudes pendientes de aprobación**")
    try:
        apr_r = client.get("/api/curador/aprobaciones")
        aprobaciones = apr_r.json().get("aprobaciones", [])
        if aprobaciones:
            for apr in aprobaciones:
                col1, col2, col3 = st.columns([3, 1, 1])
                with col1:
                    st.write(f"📋 **Acción:** {apr.get('action', 'N/A')}")
                with col2:
                    if st.button("✅ Aprobar", key=f"ap_{apr.get('id')}"):
                        apr_r2 = client.post(
                            "/api/curador/aprobar",
                            json={"solicitud_id": apr.get('id'), "decision": "aprobado", "por": "Usuario Dashboard"}
                        )
                        st.success(f"Aprobada ID {apr.get('id')}")
                        st.rerun()
                with col3:
                    if st.button("❌ Rechazar", key=f"re_{apr.get('id')}"):
                        apr_r2 = client.post(
                            "/api/curador/aprobar",
                            json={"solicitud_id": apr.get('id'), "decision": "rechazado", "por": "Usuario Dashboard"}
                        )
                        st.error(f"Rechazada ID {apr.get('id')}")
                        st.rerun()
        else:
            st.info("No hay solicitudes de aprobación pendientes.")
    except Exception as e:
        st.error(f"Error al cargar aprobaciones: {e}")

    st.markdown("---")
    st.markdown("**Historial de aprobaciones**")
    try:
        hist_r = client.get("/api/curador/aprobaciones", params={"estado": "aprobado"})
        historial = hist_r.json().get("aprobaciones", [])
        if historial:
            df_hist = pd.DataFrame(historial)
            st.dataframe(df_hist[["id", "decision", "por", "timestamp_utc"]],
                         column_config={"timestamp_utc": st.column_config.DatetimeColumn("Fecha", format="HH:MM:ss")},
                         height=200)
        else:
            st.info("No hay aprobaciones en el historial.")
    except Exception as e:
        st.error(f"Error: {e}")

# --- Pestaña 5: Métricas y Datos ---
with tab5:
    st.subheader("📈 Datos de Puno (SQLite)")

    col1, col2 = st.columns(2)
    with col1:
        st.markdown("**Resumen base**")
        try:
            res = resumen_base()
            st.write(f"**Filas totales:** {res.get('filas', 'N/A')}")
            st.write(f"**Primera medición:** {res.get('primera', 'N/A')}")
            st.write(f"**Última medición:** {res.get('ultima', 'N/A')}")
            st.write(f"**Fuente:** {res.get('fuente', 'N/A')}")
        except Exception as e:
            st.error(f"Error: {e}")

    with col2:
        st.markdown("**Última medición detallada**")
        try:
            ult = leer_ultima_medicion()
            if ult:
                st.write(f"**Temperatura:** {ult.get('temperature_c', '?')} °C")
                st.write(f"**Humedad:** {ult.get('humidity_pct', '?')} %")
                st.write(f"**Luz:** {ult.get('light_raw', '?')} (raw)")
                st.write(f"**PIR:** {ult.get('pir', '?')} (movimiento)")
                st.write(f"**Fuente:** {ult.get('source', 'N/A')}")
            else:
                st.info("No hay mediciones en la base.")
        except Exception as e:
            st.error(f"Error: {e}")

    st.markdown("---")
    st.markdown("**Cargar eventos del día**")
    fe = st.text_input("Fecha para eventos (YYYY-MM-DD)", value=datetime.now(timezone.utc).strftime("%Y-%m-%d"))
    if st.button("Cargar eventos del día"):
        try:
            ev_r = client.get("/api/curador/eventos", params={"fecha": fe})
            evts = ev_r.json().get("eventos", [])
            if evts:
                st.dataframe(pd.DataFrame(evts)[["id", "type", "agent", "severity", "timestamp_utc",
                                              "payload", "trace_id"]], height=400)
            else:
                st.info("No hay eventos para esa fecha.")
        except Exception as e:
            st.error(f"Error: {e}")

    st.markdown("---")
    st.subheader("🗂️ Perfiles de material")
    try:
        profiles_dir = settings.profiles_dir
        if profiles_dir.exists():
            profs = list(profiles_dir.glob("*.json"))
            st.write(f"Perfiles configurados: {len(profs)}")
            for p in profs:
                st.caption(f"- {p.stem}: temperatura {p.read_text().get('temperature_c', {}).get('min', '?')}-{p.read_text().get('temperature_c', {}).get('max', '?')} °C")
        else:
            st.info("Directorio de perfiles no encontrado.")
    except Exception as e:
        st.error(f"Error: {e}")

# --- Footer ---
st.sidebar.markdown("---")
st.sidebar.caption(
    "CuradorAI Dashboard • Datos simulados de Puno (259,201 filas) • "
    "Sin ESP32 conectado • Modo determinístico sin llama-server"
)

# --- Auto-refresh cada 5 segundos en las pestañas principales ---
if "last_refresh" not in st.session_state:
    st.session_state.last_refresh = time.time()
if time.time() - st.session_state.last_refresh > 5:
    st.session_state.last_refresh = time.time()
    st.rerun()
