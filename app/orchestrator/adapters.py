"""Adapta salidas existentes de Analyst y Curator a posiciones comunes."""

from __future__ import annotations

from typing import TYPE_CHECKING

from app.orchestrator.posicion import Posicion

if TYPE_CHECKING:
    from app.agents.analyst import ResultadoAnalista
    from app.agents.curator import ResultadoCurador


def posicion_analyst(
    resultado: "ResultadoAnalista",
    advertencias_sensor: list[str] | None = None,
    ronda: int = 1,
) -> Posicion:
    """La predicción conserva su riesgo; las advertencias reducen confianza."""
    advertencias = list(resultado.advertencias) + list(advertencias_sensor or [])
    confianza = 0.8 if resultado.entrenado else 0.3
    confianza = max(0.0, min(1.0, confianza - 0.1 * len(advertencias)))
    return Posicion(
        agente="analyst",
        riesgo=resultado.riesgo,
        confianza=confianza,
        motivo=resultado.motivo_riesgo,
        evidencia=[{
            "temperatura": resultado.temperatura,
            "humedad": resultado.humedad,
            "origen_utc": resultado.origen_utc,
            "objetivo_utc": resultado.objetivo_utc,
        }],
        trace_id=resultado.trace_id,
        ronda=ronda,
    )


def posicion_curator(resultado: "ResultadoCurador", ronda: int) -> Posicion | None:
    """Una negativa o un rechazo no constituyen una postura documental."""
    if resultado.ruta != "llm" or not resultado.aprobado:
        return None
    salida = resultado.salida
    return Posicion(
        agente="curator",
        riesgo=salida.risk_level,
        confianza=salida.confidence,
        motivo=salida.summary,
        evidencia=list(resultado.citas),
        trace_id=getattr(resultado, "trace_id", ""),
        ronda=ronda,
    )


def construir_pregunta(
    material: str, motivo_riesgo: str, contraejemplo: bool = False
) -> str:
    pregunta = f"Evidencia documental sobre riesgo alto de {material}: {motivo_riesgo}"
    if contraejemplo:
        pregunta += " ¿Qué evidencia contradice o limita esta alerta?"
    return pregunta
