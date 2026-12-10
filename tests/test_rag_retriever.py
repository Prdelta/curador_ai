"""Pruebas del retriever híbrido y de la construcción de citas."""

from __future__ import annotations

import numpy as np

from app.rag.chunking import Chunk
from app.rag.citations import construir_citas
from app.rag.embeddings import Embedder
from app.rag.retriever import Retriever
from app.rag.store import VectorStore


def _chunk(i: int, page: int, texto: str) -> Chunk:
    return Chunk(
        id=f"ICOM-CC:{page}:{i}",
        source="ICOM-CC",
        page=page,
        text=texto,
        title="Guía",
        year="2020",
        chunk_index=i,
    )


def _store_con_dos_temas(tmp_path) -> tuple[VectorStore, Embedder]:
    embedder = Embedder("modelo_que_no_existe_para_forzar_fallback")
    chunks = [
        _chunk(0, 1, "La humedad relativa recomendada para papel es de 40 a 60 por ciento."),
        _chunk(1, 2, "El nivel de iluminacion para fotografia no debe superar los 50 lux."),
    ]
    store = VectorStore(tmp_path / "vs")
    store.agregar(chunks, embedder.embed([c.text for c in chunks]))
    return store, embedder


def test_bm25_aporta_en_corpus_pequeno(tmp_path):
    """Con 2 documentos el IDF clásico de Okapi vale 0; el de Lucene no."""
    store, embedder = _store_con_dos_temas(tmp_path)
    # El backend de hashing obtiene cosenos más bajos que e5, así que se usa
    # un umbral propio (el 0.60 por defecto está calibrado para e5).
    retriever = Retriever(store, embedder, umbral_fuerza=0.50)
    resultados = retriever.buscar("humedad relativa papel", top_k=2)
    assert resultados[0].chunk["page"] == 1
    assert resultados[0].score_bm25 > 0.0
    assert resultados[0].score_total > 0.0
    assert retriever.recuperacion_fuerte(resultados) is True


def test_retriever_ordena_por_relevancia(tmp_path):
    store, embedder = _store_con_dos_temas(tmp_path)
    retriever = Retriever(store, embedder)
    resultados = retriever.buscar("lux iluminacion fotografia", top_k=2)
    assert resultados[0].chunk["page"] == 2


def test_citas_descartan_resultados_sin_relevancia(tmp_path):
    store, embedder = _store_con_dos_temas(tmp_path)
    retriever = Retriever(store, embedder)
    resultados = retriever.buscar("humedad relativa papel", top_k=2)
    # El segundo resultado no comparte términos ni similitud: score 0
    assert resultados[1].score_total == 0.0
    citas = construir_citas(resultados, "humedad relativa papel")
    assert len(citas) == 1
    assert citas[0].page == 1
    assert "humedad relativa" in citas[0].quote.lower()


def test_retriever_vacio_no_falla(tmp_path):
    store = VectorStore(tmp_path / "vs")
    embedder = Embedder("modelo_que_no_existe_para_forzar_fallback")
    retriever = Retriever(store, embedder)
    assert retriever.buscar("cualquier cosa") == []
    assert retriever.recuperacion_fuerte([]) is False


def test_fuera_de_alcance_no_es_recuperacion_fuerte(tmp_path):
    """Una consulta sin relación con el corpus no debe superar el umbral."""
    store, embedder = _store_con_dos_temas(tmp_path)
    retriever = Retriever(store, embedder, umbral_fuerza=0.50)
    resultados = retriever.buscar("¿qué hora es en Tokio ahora?", top_k=2)
    # Sin términos ni similitud real con el corpus: puntuación muy baja
    # (el fallback por hashing puede dar colisiones aisladas, pero irrelevante)
    assert resultados[0].score_total < 0.30
    assert retriever.recuperacion_fuerte(resultados) is False
    # Las citas respetan el mismo umbral: no se cita nada débil
    assert construir_citas(
        resultados, "¿qué hora es en Tokio ahora?", minimo_score=retriever.umbral_fuerza
    ) == []
