"""Posición estructurada que un agente aporta a una deliberación."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field


@dataclass(frozen=True)
class Posicion:
    agente: str
    riesgo: str
    confianza: float
    motivo: str
    evidencia: list[dict] = field(default_factory=list)
    trace_id: str = ""
    ronda: int = 1

    def to_dict(self) -> dict:
        return asdict(self)
