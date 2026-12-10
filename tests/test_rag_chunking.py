"""Pruebas de chunking y extracción de texto."""

from __future__ import annotations

from app.rag.chunking import chunk_pagina, chunk_paginas
from app.rag.extract import Pagina, limpiar_texto


def _pagina(texto: str, page: int = 1) -> Pagina:
    return Pagina(
        source="ICOM-CC",
        page=page,
        text=texto,
        title="Guía de conservación",
        year="2020",
        path="doc.pdf",
    )


def test_limpiar_texto_normaliza_espacios():
    sucio = "Hola   mundo\r\n\r\n\r\nSegunda   línea.  "
    limpio = limpiar_texto(sucio)
    assert "  " not in limpio
    assert "\r" not in limpio
    assert limpio.startswith("Hola mundo")


def test_chunk_pagina_genera_chunks_con_solape():
    palabras = [f"palabra{i}" for i in range(2000)]
    texto = " ".join(palabras)
    chunks = chunk_pagina(_pagina(texto), chunk_tokens=600, overlap_tokens=100)
    assert len(chunks) >= 2
    # Cada chunk conserva fuente y página
    for chunk in chunks:
        assert chunk.source == "ICOM-CC"
        assert chunk.page == 1
        assert chunk.text
    # El solape debe existir: las últimas palabras del primer chunk son el
    # inicio del segundo (600 tokens ≈ 450 palabras, solape 100 ≈ 75 palabras).
    final_primero = chunks[0].text.split()[-75:]
    inicio_segundo = chunks[1].text.split()[:75]
    assert final_primero == inicio_segundo


def test_chunk_pagina_vacia_devuelve_vacio():
    assert chunk_pagina(_pagina("")) == []


def test_chunk_paginas_conserva_paginas():
    paginas = [_pagina("texto " * 500, page=1), _pagina("otro " * 500, page=2)]
    chunks = chunk_paginas(paginas)
    assert any(c.page == 1 for c in chunks)
    assert any(c.page == 2 for c in chunks)
    # IDs únicos
    ids = [c.id for c in chunks]
    assert len(ids) == len(set(ids))
