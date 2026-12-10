"""Herramientas locales de la allowlist (Sección 5.2 del plan).

Todas devuelven un dict para que el ExecutorAgent pueda registrar el resultado.
No hay tool calling nativo del LLM: el orquestador elige y valida la herramienta.

`control_actuator` es un *stub seguro*: no hay controlador de hardware conectado
en este entorno. Devuelve `ejecutado=False` y deja constancia de la intención.
Nunca se ejecuta sin aprobación humana (la comprueba el ExecutorAgent).
"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

from app.config import settings
from app.db import EVENT_SISTEMA, SEVERIDAD_INFO, registrar_evento


def read_sensor_window(db_path=None, ventana_minutos: int = 60, **kwargs) -> dict:
    from dataclasses import asdict

    from app.agents.sensor import SensorAgent

    ruta = Path(db_path) if db_path else None
    resultado = SensorAgent(ventana_minutos=int(ventana_minutos), db_path=ruta).ejecutar()
    return asdict(resultado)


def get_forecast(material: str = "papel", db_path=None, config_path=None, **kwargs) -> dict:
    from dataclasses import asdict

    from app.agents.analyst import AnalystAgent

    resultado = AnalystAgent(
        material=material,
        db_path=Path(db_path) if db_path else None,
        config_path=Path(config_path) if config_path else None,
    ).ejecutar()
    return asdict(resultado)


def search_docs(pregunta: str, vectorstore=None, top_k: int = 3, **kwargs) -> dict:
    from app.rag.embeddings import Embedder
    from app.rag.retriever import Retriever
    from app.rag.store import VectorStore

    store = VectorStore(Path(vectorstore) if vectorstore else settings.vectorstore_dir)
    if store.tamano() == 0:
        return {"resultados": [], "motivo": "vector store vacío"}
    retriever = Retriever(store, Embedder(settings.embedding_model))
    resultados = retriever.buscar(pregunta, top_k=int(top_k))
    return {
        "resultados": [
            {
                "source": r.chunk["source"],
                "page": r.chunk["page"],
                "score": round(r.score_total, 3),
                "quote": r.chunk["text"][:200],
            }
            for r in resultados
        ]
    }


def get_material_profile(material: str = "papel", **kwargs) -> dict:
    perfil = settings.material_profiles.get(material)
    return {"material": material, "perfil": perfil or {}}


def create_report(contenido: str, fecha: str | None = None, **kwargs) -> dict:
    fecha = fecha or datetime.now(timezone.utc).strftime("%Y-%m-%d")
    destino = Path(kwargs.get("directorio") or settings.reports_dir)
    destino.mkdir(parents=True, exist_ok=True)
    ruta = destino / f"informe_{fecha}.md"
    ruta.write_text(contenido, encoding="utf-8")
    return {"guardado": True, "ruta": str(ruta)}


def update_dashboard(estado: dict | None = None, db_path=None, **kwargs) -> dict:
    try:
        registrar_evento(
            tipo=EVENT_SISTEMA,
            severidad=SEVERIDAD_INFO,
            agente="executor",
            payload=json.dumps(estado or {}, ensure_ascii=False),
            path=Path(db_path) if db_path else None,
        )
        return {"publicado": True}
    except FileNotFoundError:
        return {"publicado": False, "motivo": "base de datos no disponible"}


def schedule_task(tarea: str, cuando: str | None = None, db_path=None, **kwargs) -> dict:
    try:
        registrar_evento(
            tipo=EVENT_SISTEMA,
            severidad=SEVERIDAD_INFO,
            agente="executor",
            payload=json.dumps(
                {"recordatorio": tarea, "cuando": cuando}, ensure_ascii=False
            ),
            path=Path(db_path) if db_path else None,
        )
        return {"registrado": True, "planificador_activo": False}
    except FileNotFoundError:
        return {"registrado": False, "motivo": "base de datos no disponible"}


def send_telegram(mensaje: str, **kwargs) -> dict:
    """Solo si el usuario configuró un token; si no, no hace ninguna llamada de red."""
    if not settings.telegram_bot_token or not settings.telegram_chat_id:
        return {"enviado": False, "motivo": "Telegram no configurado (sin token/chat)"}
    import requests

    url = f"https://api.telegram.org/bot{settings.telegram_bot_token}/sendMessage"
    respuesta = requests.post(
        url,
        json={"chat_id": settings.telegram_chat_id, "text": mensaje},
        timeout=10,
    )
    respuesta.raise_for_status()
    return {"enviado": True, "respuesta": respuesta.json().get("ok", False)}


def control_actuator(accion: str, **kwargs) -> dict:
    """Acción física: sólo intención registrada; requiere hardware real."""
    return {
        "ejecutado": False,
        "motivo": "sin controlador de hardware configurado en este entorno",
        "accion": accion,
    }
