"""Chunking de páginas (Sección 4.2, paso 2).

Chunks de 500–800 tokens con 100 de solape. Como el conteo exacto de tokens
depende del tokenizer del modelo, aquí se usa una aproximación estable:
1 token ≈ 0.75 palabras, de modo que:

- objetivo 600 tokens ≈ 450 palabras
- solape 100 tokens ≈ 75 palabras

Cada chunk conserva `source`, `page` y un índice, para que la cita posterior
pueda señalar fuente y página exactas.
"""

from __future__ import annotations

from dataclasses import dataclass, asdict

from app.rag.extract import Pagina

TOKENS_POR_PALABRA = 0.75  # aproximación conservadora


@dataclass
class Chunk:
    id: str
    source: str
    page: int
    text: str
    title: str | None
    year: str | None
    chunk_index: int

    def to_dict(self) -> dict:
        return asdict(self)


def _palabras(texto: str) -> list[str]:
    return texto.split()


def chunk_pagina(
    pagina: Pagina,
    chunk_tokens: int = 600,
    overlap_tokens: int = 100,
) -> list[Chunk]:
    """Divide una página en chunks con solape, respetando los límites de palabras."""
    palabras = _palabras(pagina.text)
    if not palabras:
        return []

    tam = max(1, int(chunk_tokens * TOKENS_POR_PALABRA))
    solape = max(0, min(tam - 1, int(overlap_tokens * TOKENS_POR_PALABRA)))
    paso = tam - solape

    chunks: list[Chunk] = []
    idx = 0
    inicio = 0
    while inicio < len(palabras):
        fin = min(len(palabras), inicio + tam)
        texto = " ".join(palabras[inicio:fin]).strip()
        if texto:
            chunks.append(
                Chunk(
                    id=f"{pagina.source}:{pagina.page}:{idx}",
                    source=pagina.source,
                    page=pagina.page,
                    text=texto,
                    title=pagina.title,
                    year=pagina.year,
                    chunk_index=idx,
                )
            )
            idx += 1
        if fin >= len(palabras):
            break
        inicio += paso
    return chunks


def chunk_paginas(
    paginas: list[Pagina],
    chunk_tokens: int = 600,
    overlap_tokens: int = 100,
) -> list[Chunk]:
    """Chunking de todas las páginas de todos los documentos."""
    chunks: list[Chunk] = []
    for pagina in paginas:
        chunks.extend(chunk_pagina(pagina, chunk_tokens, overlap_tokens))
    return chunks
