"""Vector store persistente con numpy (equivalente local a Chroma).

Chroma no se puede usar en este equipo porque Windows bloquea la DLL de gRPC
(`cygrpc`) mediante una directiva de Control de aplicaciones. Este store cubre
la misma función del plan:

- persistencia en disco (`embeddings.npy` + `chunks.json`)
- búsqueda por similitud coseno
- metadata por chunk (fuente, página, texto)

Es determinista, local y sin dependencias de red.
"""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np

from app.rag.chunking import Chunk


class VectorStore:
    def __init__(self, directorio: Path):
        self.directorio = Path(directorio)
        self.directorio.mkdir(parents=True, exist_ok=True)
        self.embeddings_path = self.directorio / "embeddings.npy"
        self.chunks_path = self.directorio / "chunks.json"
        self.embeddings: np.ndarray | None = None
        self.chunks: list[dict] = []
        self._cargar()

    def _cargar(self) -> None:
        if self.embeddings_path.exists() and self.chunks_path.exists():
            self.embeddings = np.load(self.embeddings_path)
            self.chunks = json.loads(self.chunks_path.read_text(encoding="utf-8"))
            if len(self.chunks) != len(self.embeddings):
                raise ValueError(
                    "Inconsistencia en el vector store: chunks y embeddings no coinciden. "
                    "Vuelve a ejecutar la ingesta."
                )

    def vaciar(self) -> None:
        self.embeddings = None
        self.chunks = []

    def agregar(self, chunks: list[Chunk], embeddings: np.ndarray) -> None:
        if len(chunks) != len(embeddings):
            raise ValueError("El número de chunks y embeddings debe coincidir")
        if not chunks:
            return
        nuevos = np.asarray(embeddings, dtype=np.float32)
        if self.embeddings is None or len(self.embeddings) == 0:
            self.embeddings = nuevos
        else:
            self.embeddings = np.vstack([self.embeddings, nuevos])
        self.chunks.extend(chunk.to_dict() for chunk in chunks)

    def guardar(self) -> None:
        if self.embeddings is None:
            self.embeddings = np.zeros((0, 0), dtype=np.float32)
        np.save(self.embeddings_path, self.embeddings)
        self.chunks_path.write_text(
            json.dumps(self.chunks, ensure_ascii=False, indent=2), encoding="utf-8"
        )

    def buscar(self, consulta_embedding: np.ndarray, top_k: int = 5) -> list[tuple[dict, float]]:
        """Devuelve los `top_k` chunks más similares (coseno) con su puntuación."""
        if self.embeddings is None or len(self.embeddings) == 0:
            return []
        q = np.asarray(consulta_embedding, dtype=np.float32).ravel()
        norma = np.linalg.norm(q)
        if norma > 0:
            q = q / norma
        scores = self.embeddings @ q
        orden = np.argsort(-scores)[:top_k]
        return [(self.chunks[i], float(scores[i])) for i in orden]

    def tamano(self) -> int:
        return len(self.chunks)
