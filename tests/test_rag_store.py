"""Pruebas del vector store numpy persistente."""

from __future__ import annotations

import numpy as np

from app.rag.chunking import Chunk
from app.rag.store import VectorStore


def _chunk(i: int, texto: str) -> Chunk:
    return Chunk(
        id=f"doc:1:{i}",
        source="ICOM-CC",
        page=1,
        text=texto,
        title="Guía",
        year="2020",
        chunk_index=i,
    )


def test_store_vacio_busqueda_vacia(tmp_path):
    store = VectorStore(tmp_path / "vs")
    assert store.tamano() == 0
    assert store.buscar(np.zeros(4, dtype=np.float32), top_k=3) == []


def test_store_agregar_guardar_cargar(tmp_path):
    ruta = tmp_path / "vs"
    store = VectorStore(ruta)
    chunks = [_chunk(0, "papel humedad"), _chunk(1, "metal corrosión")]
    embeddings = np.array([[1.0, 0.0], [0.0, 1.0]], dtype=np.float32)
    store.agregar(chunks, embeddings)
    store.guardar()

    recargado = VectorStore(ruta)
    assert recargado.tamano() == 2
    assert recargado.chunks[0]["text"] == "papel humedad"


def test_store_busqueda_por_similitud(tmp_path):
    store = VectorStore(tmp_path / "vs")
    chunks = [_chunk(0, "papel"), _chunk(1, "metal")]
    store.agregar(chunks, np.array([[1.0, 0.0], [0.0, 1.0]], dtype=np.float32))
    resultados = store.buscar(np.array([1.0, 0.0], dtype=np.float32), top_k=1)
    assert resultados[0][0]["text"] == "papel"
    assert resultados[0][1] > 0.9


def test_store_inconsistencia_detectada(tmp_path):
    ruta = tmp_path / "vs"
    store = VectorStore(ruta)
    store.agregar([_chunk(0, "x")], np.array([[1.0, 0.0]], dtype=np.float32))
    store.guardar()
    # Corromper: dejar 2 chunks pero 1 embedding
    store.chunks.append(_chunk(1, "y").to_dict())
    store.guardar()
    try:
        VectorStore(ruta)
    except ValueError:
        return
    raise AssertionError("Debería detectar la inconsistencia chunks/embeddings")
