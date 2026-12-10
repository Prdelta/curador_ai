"""Citas obligatorias (Sección 4.2, paso 6).

Cada cita lleva fuente, página y una cita textual extraída del chunk
recuperado. El Curador y el Auditor trabajan sobre esta estructura.
"""

from __future__ import annotations

from dataclasses import dataclass, asdict

from app.rag.retriever import ResultadoRecuperacion


@dataclass
class Cita:
    source: str
    page: int
    quote: str
    score: float

    def to_dict(self) -> dict:
        return asdict(self)


def _frase_relevante(texto: str, consulta: str, max_palabras: int = 40) -> str:
    """Selecciona la frase del chunk con más solape con la consulta."""
    frases = [f.strip() for f in texto.replace("\n", " ").split(".") if f.strip()]
    if not frases:
        return " ".join(texto.split()[:max_palabras])
    terminos = {t.lower() for t in consulta.split() if len(t) > 3}
    mejor, mejor_score = frases[0], -1
    for frase in frases:
        palabras = {p.lower().strip(".,;:()") for p in frase.split()}
        score = len(terminos & palabras)
        if score > mejor_score:
            mejor, mejor_score = frase, score
    palabras = mejor.split()
    return " ".join(palabras[:max_palabras]).strip()


def construir_citas(
    resultados: list[ResultadoRecuperacion],
    consulta: str,
    minimo_score: float = 0.0,
) -> list[Cita]:
    """Convierte resultados recuperados en citas con fuente, página y texto.

    Se descartan los resultados con puntuación 0 (no comparten ningún término
    ni similitud con la consulta) y los que queden por debajo de `minimo_score`.

    El llamador debe pasar `retriever.umbral_fuerza` para que las citas
    respeten la misma política de "recuperación débil => no responder". Con
    e5, un texto irrelevante puede tener similitud coseno alta (~0.75), así
    que el umbral es necesario aunque la puntuación no sea exactamente 0.
    """
    citas: list[Cita] = []
    for resultado in resultados:
        if resultado.score_total <= 0.0 or resultado.score_total < minimo_score:
            continue
        chunk = resultado.chunk
        citas.append(
            Cita(
                source=chunk["source"],
                page=int(chunk["page"]),
                quote=_frase_relevante(chunk["text"], consulta),
                score=resultado.score_total,
            )
        )
    return citas
