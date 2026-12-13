"""Auditor determinista de posiciones: detecta divergencias y posturas débiles."""

from __future__ import annotations

from dataclasses import dataclass, field

from app.orchestrator.posicion import Posicion

_ORDEN_RIESGO = {"bajo": 0, "medio": 1, "alto": 2}


@dataclass(frozen=True)
class RevisionDeliberacion:
    conflicto: bool
    motivos: list[str] = field(default_factory=list)


class AuditorDeliberacion:
    def __init__(self, umbral_confianza: float = 0.4):
        self.umbral_confianza = umbral_confianza

    def auditar(
        self, pos_analyst: Posicion, pos_curator: Posicion | None
    ) -> RevisionDeliberacion:
        for posicion in (pos_analyst, pos_curator):
            if posicion is not None and posicion.riesgo not in _ORDEN_RIESGO:
                raise ValueError(f"Riesgo desconocido: {posicion.riesgo}")

        if pos_curator is None:
            return RevisionDeliberacion(True, ["sin_postura_documental"])

        motivos: list[str] = []
        distancia = abs(
            _ORDEN_RIESGO[pos_analyst.riesgo] - _ORDEN_RIESGO[pos_curator.riesgo]
        )
        if distancia >= 2:
            motivos.append("R1_riesgo_divergente")
        for posicion in (pos_analyst, pos_curator):
            if posicion.confianza < self.umbral_confianza:
                motivos.append(f"R2_confianza_debil:{posicion.agente}")
        if not pos_curator.evidencia:
            motivos.append("R3_sin_evidencia")
        return RevisionDeliberacion(bool(motivos), motivos)
