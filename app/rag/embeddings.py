"""Embeddings (Sección 4.2, paso 3).

Usa `intfloat/multilingual-e5-small` en CPU para no competir por la VRAM del
LLM. Los documentos se indexan con el prefijo `passage: ` y las consultas con
`query: `, como espera el entrenamiento de los modelos e5.

Si el modelo no está disponible (sin internet o incompatibilidad), cae a un
embedder determinista por hashing de palabras: no es semántico, pero mantiene
el pipeline funcional y reproducible sin red.

El fallback se marca explícitamente en `backend` para que la evaluación y el
informe distingan ambos casos.
"""

from __future__ import annotations

import hashlib
from typing import Sequence

import numpy as np

DIM_FALLBACK = 384

# Los modelos e5 se entrenaron con prefijos asimétricos: "query: " para la
# consulta y "passage: " para los documentos. Sin ellos la calidad baja.
PREFIJO_E5 = {"query": "query: ", "passage": "passage: "}


def _tokens(texto: str) -> list[str]:
    return [t for t in texto.lower().split() if t.strip()]


class Embedder:
    """Embedder con backend semántico (sentence-transformers) o fallback hash."""

    def __init__(self, model_name: str = "intfloat/multilingual-e5-small", prefer_gpu: bool = False):
        self.model_name = model_name
        self.backend = "hash-fallback"
        self.dim = DIM_FALLBACK
        self._model = None
        try:
            from sentence_transformers import SentenceTransformer

            device = "cuda" if prefer_gpu else "cpu"
            self._model = SentenceTransformer(model_name, device=device)
            self.dim = int(self._model.get_sentence_embedding_dimension())
            self.backend = "sentence-transformers"
        except Exception:  # noqa: BLE001 — sin modelo, seguimos con fallback
            self._model = None

    def embed(self, textos: Sequence[str]) -> np.ndarray:
        """Devuelve una matriz (n, dim) normalizada en L2."""
        if not textos:
            return np.zeros((0, self.dim), dtype=np.float32)
        if self._model is not None:
            vectores = self._model.encode(
                list(textos), normalize_embeddings=True, show_progress_bar=False
            )
            return np.asarray(vectores, dtype=np.float32)
        return self._embed_hash(textos)

    def _con_prefijo(self, textos: Sequence[str], tipo: str) -> list[str]:
        """Añade el prefijo e5 solo si el backend semántico está activo."""
        if self.backend != "sentence-transformers" or "e5" not in self.model_name.lower():
            return list(textos)
        return [PREFIJO_E5[tipo] + texto for texto in textos]

    def embed_documents(self, textos: Sequence[str]) -> np.ndarray:
        """Embeddings de los chunks para indexar (prefijo `passage:`)."""
        return self.embed(self._con_prefijo(textos, "passage"))

    def embed_query(self, texto: str) -> np.ndarray:
        """Embedding de una consulta (prefijo `query:`), vector 1-D."""
        return self.embed(self._con_prefijo([texto], "query"))[0]

    def _embed_hash(self, textos: Sequence[str]) -> np.ndarray:
        """Bolsa de palabras con hashing: determinista y offline."""
        matriz = np.zeros((len(textos), self.dim), dtype=np.float32)
        for i, texto in enumerate(textos):
            for token in _tokens(texto):
                h = int(hashlib.md5(token.encode("utf-8")).hexdigest(), 16)
                matriz[i, h % self.dim] += 1.0
            norma = np.linalg.norm(matriz[i])
            if norma > 0:
                matriz[i] /= norma
        return matriz
