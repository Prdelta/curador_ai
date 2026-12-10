"""Pruebas del CuratorAgent (sin llama-server: cliente LLM inyectado)."""

from __future__ import annotations

import json

from app.agents.curator import NEGATIVA, CuratorAgent
from app.rag.chunking import Chunk
from app.rag.embeddings import Embedder
from app.rag.retriever import Retriever
from app.rag.store import VectorStore

PREGUNTA = "humedad relativa papel"
CITA = "La humedad relativa recomendada para papel es de 40 a 60 por ciento"


def _curator(tmp_path, llm, umbral: float = 0.45):
    embedder = Embedder("modelo_que_no_existe_para_forzar_fallback")
    textos = [
        f"{CITA}. La temperatura debe mantenerse entre 18 y 24 grados Celsius.",
        "El nivel de iluminacion para fotografia no debe superar los 50 lux.",
    ]
    chunks = [
        Chunk(f"ICOM-CC:{i+1}:0", "ICOM-CC", i + 1, t, "Guía", "2020", 0)
        for i, t in enumerate(textos)
    ]
    store = VectorStore(tmp_path / "vs")
    store.agregar(chunks, embedder.embed(textos))
    retriever = Retriever(store, embedder, umbral_fuerza=umbral)
    return CuratorAgent(retriever, material="papel", client=llm)


def _json_valido(source="ICOM-CC", page=1, needs_human=True) -> str:
    return json.dumps({
        "risk_level": "medio",
        "summary": "La humedad está en el rango indicado para papel.",
        "evidence": [{"source": source, "page": page, "quote": CITA}],
        "recommendations": [{
            "action": "ventilar",
            "priority": "media",
            "deadline": "hoy",
            "requires_human": True,
        }],
        "confidence": 0.82,
        "needs_human": needs_human,
    }, ensure_ascii=False)


class _LLM:
    """LLM falso: devuelve respuestas en orden y registra las llamadas."""

    def __init__(self, *respuestas: str):
        self.respuestas = list(respuestas)
        self.llamadas = 0

    def __call__(self, mensajes):
        self.llamadas += 1
        if not self.respuestas:
            raise AssertionError("El LLM no debería ser llamado")
        return self.respuestas.pop(0)


def test_negativa_no_llama_al_llm(tmp_path):
    llm = _LLM()
    curador = _curator(tmp_path, llm)
    resultado = curador.consultar("¿qué hora es en Tokio ahora?")

    assert llm.llamadas == 0
    assert resultado.ruta == "negativa"
    assert resultado.aprobado is True
    assert NEGATIVA in resultado.salida.summary
    assert resultado.salida.evidence == []
    assert resultado.salida.needs_human is True
    assert resultado.citas == []


def test_respuesta_valida_con_cita(tmp_path):
    llm = _LLM(_json_valido())
    curador = _curator(tmp_path, llm)
    resultado = curador.consultar(PREGUNTA)

    assert llm.llamadas == 1
    assert resultado.ruta == "llm"
    assert resultado.aprobado is True
    assert resultado.salida.evidence[0].source == "ICOM-CC"
    assert resultado.salida.evidence[0].page == 1
    assert resultado.salida.evidence[0].quote == CITA
    assert resultado.citas


def test_reintento_tras_alucinacion(tmp_path):
    # Primero inventa la fuente; tras la crítica del auditor, la corrige
    llm = _LLM(_json_valido(source="FuenteInventada"), _json_valido())
    curador = _curator(tmp_path, llm)
    resultado = curador.consultar(PREGUNTA)

    assert llm.llamadas == 2
    assert resultado.ruta == "llm"
    assert resultado.aprobado is True
    assert resultado.salida.evidence[0].source == "ICOM-CC"


def test_rechazo_si_agota_intentos(tmp_path):
    llm = _LLM(_json_valido(source="FuenteInventada"), _json_valido(page=99))
    curador = _curator(tmp_path, llm)
    resultado = curador.consultar(PREGUNTA)

    assert llm.llamadas == 2
    assert resultado.ruta == "rechazado"
    assert resultado.aprobado is False
    assert NEGATIVA in resultado.salida.summary
    assert any("no recuperada" in m for m in resultado.motivos_auditoria)


def test_json_invalido(tmp_path):
    llm = _LLM("esto no es JSON")
    curador = _curator(tmp_path, llm)
    curador.max_intentos = 1
    resultado = curador.consultar(PREGUNTA)
    assert resultado.ruta == "invalido"
    assert NEGATIVA in resultado.salida.summary


def test_servidor_no_disponible(tmp_path):
    def llm(mensajes):
        raise RuntimeError("Connection refused")

    curador = _curator(tmp_path, llm)
    resultado = curador.consultar(PREGUNTA)
    assert resultado.ruta == "sin_servidor"
    assert "Connection refused" in resultado.error
    assert NEGATIVA in resultado.salida.summary


def test_cita_inventada_rechazada_por_el_auditor(tmp_path):
    """El auditor rechaza una cita textual que no aparece en el contexto."""
    salida_json = _json_valido().replace(CITA, "Texto inventado que no está en el documento.")
    llm = _LLM(salida_json, salida_json)
    curador = _curator(tmp_path, llm)
    resultado = curador.consultar(PREGUNTA)
    assert resultado.ruta == "rechazado"
    assert any("no aparece textualmente" in m for m in resultado.motivos_auditoria)
