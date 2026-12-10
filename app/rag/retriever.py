"""Búsqueda híbrida BM25 + vectorial (Sección 4.2, paso 5).

Combina la similitud coseno **absoluta** con BM25. No se usa normalización
min-max: con ella el mejor resultado de cualquier consulta valía 1.0 y el
umbral de "recuperación fuerte" nunca se activaba, de modo que incluso una
pregunta fuera de alcance acababa citando un documento irrelevante.

La puntuación final es:

    total = (1 - peso_bm25) * max(0, coseno) + peso_bm25 * bm25 / (bm25 + K)

BM25 se satura con `bm25 / (bm25 + K)` para llevarlo a [0, 1) sin depender del
tamaño del corpus. Si la mejor puntuación queda por debajo de `UMBRAL_FUERZA`,
la recuperación se considera débil y el Curador debe negarse a responder.

Top-k configurable (4–6 por defecto, según el plan).
"""

from __future__ import annotations

import math
import re
import unicodedata
from dataclasses import dataclass

import numpy as np
from rank_bm25 import BM25Okapi

from app.rag.embeddings import Embedder
from app.rag.store import VectorStore

UMBRAL_FUERZA = 0.60  # por debajo, la recuperación se considera débil
BM25_K = 1.0          # constante de saturación de BM25

# Palabras vacías del español. Se conservan "no" y "sin" porque la negación
# cambia el sentido en conservación ("no debe superar 50 lux").
STOPWORDS = frozenset(
    """
    de la el los las un una unos unas y o u que en por para con del al es son
    se su sus lo como mas pero si a e i ni le les este esta estos estas ese
    esa esos esas ser esta estan fue fueron hay muy tambien sobre entre desde
    hasta cuando donde cual cuales quien quienes
    """.split()
)

_PUNTUACION = re.compile(r"[^0-9a-záéíóúüñ ]+")


def _sin_acentos(texto: str) -> str:
    descompuesto = unicodedata.normalize("NFKD", texto)
    return "".join(c for c in descompuesto if not unicodedata.combining(c))


def _raiz(palabra: str) -> str:
    """Plural aproximado del español: 'materiales'→'material', 'papeles'→'papel'."""
    if len(palabra) > 5 and palabra.endswith("es"):
        return palabra[:-2]
    if len(palabra) > 3 and palabra.endswith("s"):
        return palabra[:-1]
    return palabra


def _tokens(texto: str) -> list[str]:
    """Minúsculas, sin acentos ni puntuación, sin palabras vacías, plural unificado."""
    limpio = _sin_acentos(texto.lower())
    limpio = _PUNTUACION.sub(" ", limpio)
    return [
        _raiz(palabra)
        for palabra in limpio.split()
        if palabra and palabra not in STOPWORDS
    ]


class _BM25Lucene(BM25Okapi):
    """BM25Okapi con el IDF de Lucene.

    El IDF clásico de Okapi (`log(N-n+0.5) - log(n+0.5)`) vale exactamente 0
    cuando un término aparece en la mitad de los documentos (p. ej. 1 de 2),
    de modo que BM25 no aporta nada en corpus pequeños o durante las pruebas.
    La fórmula de Lucene `log(1 + (N-n+0.5)/(n+0.5))` es siempre positiva y
    evita ese caso degenerado sin cambiar el scoring.
    """

    def _calc_idf(self, nd):  # noqa: D102 — firma heredada de rank_bm25
        for word, freq in nd.items():
            self.idf[word] = math.log(
                1.0 + (self.corpus_size - freq + 0.5) / (freq + 0.5)
            )
        self.average_idf = (
            sum(self.idf.values()) / len(self.idf) if self.idf else 0.0
        )


@dataclass
class ResultadoRecuperacion:
    chunk: dict
    score_vectorial: float   # coseno absoluto en [-1, 1] (recortado a 0 en la suma)
    score_bm25: float        # BM25 saturado en [0, 1)
    score_total: float       # combinación ponderada en [0, 1)


class Retriever:
    def __init__(
        self,
        store: VectorStore,
        embedder: Embedder,
        peso_bm25: float = 0.4,
        umbral_fuerza: float = UMBRAL_FUERZA,
    ):
        self.store = store
        self.embedder = embedder
        self.peso_bm25 = peso_bm25
        # Calibrado para e5 (ver script de calibración). El backend de fallback
        # por hashing obtiene cosenos más bajos, así que en ese modo conviene
        # bajar el umbral.
        self.umbral_fuerza = umbral_fuerza
        self._bm25: BM25Okapi | None = None
        self._corpus: list[list[str]] = []
        self._reconstruir_bm25()

    def _reconstruir_bm25(self) -> None:
        if not self.store.chunks:
            self._bm25 = None
            self._corpus = []
            return
        self._corpus = [_tokens(c["text"]) for c in self.store.chunks]
        # BM25Okapi falla con corpus vacío o documentos vacíos
        if all(not doc for doc in self._corpus):
            self._bm25 = None
            return
        self._bm25 = _BM25Lucene(self._corpus)

    @staticmethod
    def _saturar_bm25(bm25: np.ndarray) -> np.ndarray:
        """Lleva BM25 (no acotado) a [0, 1) de forma monótona."""
        return np.where(bm25 > 0, bm25 / (bm25 + BM25_K), 0.0)

    def buscar(self, consulta: str, top_k: int = 5) -> list[ResultadoRecuperacion]:
        if self.store.tamano() == 0:
            return []
        q = np.asarray(self.embedder.embed_query(consulta), dtype=np.float32).ravel()
        norma = np.linalg.norm(q)
        if norma > 0:
            q = q / norma
        vectorial = np.asarray(self.store.embeddings @ q, dtype=np.float32)
        vectorial_pos = np.clip(vectorial, 0.0, None)

        if self._bm25 is not None:
            bm25 = np.asarray(
                self._bm25.get_scores(_tokens(consulta)), dtype=np.float32
            )
        else:
            bm25 = np.zeros(len(self.store.chunks), dtype=np.float32)
        bm25_sat = self._saturar_bm25(bm25)

        total = (1.0 - self.peso_bm25) * vectorial_pos + self.peso_bm25 * bm25_sat
        orden = np.argsort(-total)[:top_k]
        return [
            ResultadoRecuperacion(
                chunk=self.store.chunks[i],
                score_vectorial=float(vectorial[i]),
                score_bm25=float(bm25_sat[i]),
                score_total=float(total[i]),
            )
            for i in orden
        ]

    def recuperacion_fuerte(self, resultados: list[ResultadoRecuperacion]) -> bool:
        if not resultados:
            return False
        return resultados[0].score_total >= self.umbral_fuerza
