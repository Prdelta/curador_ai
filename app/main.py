"""Punto de entrada de la API de CuradorAI.

Expone los endpoints definidos en la Sección 5.3 del plan (CuradorAI_PLAN.md).
Extiende el panel actual del proyecto base `conservacion_esp32`.

La API NO se inicia automáticamente; se arranca con `python -m app.main`.
"""

from __future__ import annotations

from typing import Literal

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel

from app.config import settings
from app.db import (
    listar_aprobaciones,
    leer_eventos_del_dia,
    leer_ultimo_evento,
    resolver_aprobacion,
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


class AprobacionRequest(BaseModel):
    solicitud_id: int
    decision: Literal["aprobado", "rechazado"]
    por: str = "usuario"


@app.get("/health")
def health():
    """Comprobación rápida de que la API está viva."""
    return {"status": "ok", "service": "curador-ai"}


@app.get("/api/curador/estado")
def curador_estado():
    """Riesgo actual y último evento (camino rápido determinista)."""
    from app.agents.analyst import AnalystAgent
    from app.agents.sensor import SensorAgent

    sensor = SensorAgent().ejecutar()
    analista = AnalystAgent().ejecutar()
    return {
        "sensor": {"estado": sensor.estado, "filas": sensor.filas},
        "riesgo": analista.riesgo,
        "motivo": analista.motivo_riesgo,
        "ultimo_evento": leer_ultimo_evento(),
    }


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
    return curador.consultar(body.pregunta).to_dict()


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
