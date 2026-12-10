"""Prueba de integración del pipeline RAG completo (sin red ni modelo grande).

Genera un PDF temporal con PyMuPDF, lo extrae, lo chunkea, calcula embeddings
con el fallback hash (offline) y comprueba que el retriever recupera el chunk
correcto con fuente y página.
"""

from __future__ import annotations

import pymupdf

from app.rag.chunking import chunk_paginas
from app.rag.citations import construir_citas
from app.rag.embeddings import Embedder
from app.rag.extract import extraer_pdf
from app.rag.retriever import Retriever
from app.rag.store import VectorStore


def _crear_pdf(path, textos: list[str]) -> None:
    doc = pymupdf.open()
    for texto in textos:
        page = doc.new_page()
        page.insert_text((72, 72), texto)
    doc.save(str(path))
    doc.close()


def test_pipeline_completo(tmp_path):
    pdf = tmp_path / "guia.pdf"
    _crear_pdf(
        pdf,
        [
            "La humedad relativa recomendada para papel es de 40 a 60 por ciento.",
            "El metal requiere una humedad relativa entre 35 y 55 por ciento para evitar corrosión.",
        ],
    )

    # 1. Extracción
    paginas = extraer_pdf(pdf, source="ICOM-CC")
    assert len(paginas) == 2
    assert paginas[0].page == 1

    # 2. Chunking
    chunks = chunk_paginas(paginas, chunk_tokens=100, overlap_tokens=20)
    assert len(chunks) >= 2

    # 3. Embeddings con fallback (modelo inexistente -> hash offline)
    embedder = Embedder("modelo_que_no_existe_para_forzar_fallback")
    assert embedder.backend == "hash-fallback"
    embeddings = embedder.embed([c.text for c in chunks])
    assert embeddings.shape[0] == len(chunks)

    # 4. Store
    store = VectorStore(tmp_path / "vs")
    store.agregar(chunks, embeddings)
    store.guardar()
    assert store.tamano() == len(chunks)

    # 5. Retriever híbrido
    retriever = Retriever(store, embedder)
    resultados = retriever.buscar("humedad relativa papel", top_k=3)
    assert resultados
    assert resultados[0].chunk["source"] == "ICOM-CC"

    # 6. Citas con fuente y página
    citas = construir_citas(resultados, "humedad relativa papel")
    assert citas
    assert citas[0].source == "ICOM-CC"
    assert citas[0].page >= 1
    assert citas[0].quote


def test_retriever_sin_documentos(tmp_path):
    store = VectorStore(tmp_path / "vs")
    embedder = Embedder("modelo_que_no_existe_para_forzar_fallback")
    retriever = Retriever(store, embedder)
    assert retriever.buscar("cualquier cosa") == []
    assert retriever.recuperacion_fuerte([]) is False
