"""Pruebas del AuditorAgent v1 (basado en reglas, sin LLM)."""

from __future__ import annotations

from app.agents.auditor import AuditorAgent
from app.llm.schemas import CuradorOutput, Evidence, Recommendation

CONTEXTO = (
    "La humedad relativa recomendada para papel es de 40 a 60 %. "
    "La temperatura recomendada es de 18 a 24 °C. "
    "Evitar fluctuaciones bruscas de humedad relativa."
)


def _salida_valida() -> CuradorOutput:
    return CuradorOutput(
        risk_level="medio",
        summary="La HR está por encima del rango seguro para el papel.",
        evidence=[
            Evidence(
                source="ICOM-CC",
                page=12,
                quote="La humedad relativa recomendada para papel es de 40 a 60 %.",
            )
        ],
        recommendations=[
            Recommendation(
                action="ventilar",
                priority="alta",
                deadline="hoy",
                requires_human=True,
            )
        ],
        confidence=0.82,
        needs_human=True,
    )


def test_auditor_aprueba_salida_valida():
    auditor = AuditorAgent()
    resultado = auditor.auditar(_salida_valida(), CONTEXTO)
    assert resultado.aprobado is True
    assert resultado.afirmaciones_problematicas == []


def test_auditor_rechaza_cita_inexistente():
    salida = _salida_valida()
    salida.evidence[0].quote = "Esta cita no aparece en ningún documento recuperado."
    auditor = AuditorAgent()
    resultado = auditor.auditar(salida, CONTEXTO)
    assert resultado.aprobado is False
    assert any("no aparece textualmente" in p for p in resultado.afirmaciones_problematicas)


def test_auditor_rechaza_sin_evidencia():
    salida = _salida_valida()
    salida.evidence = []
    auditor = AuditorAgent()
    resultado = auditor.auditar(salida, CONTEXTO)
    assert resultado.aprobado is False
    assert any("no incluye ninguna cita" in p for p in resultado.afirmaciones_problematicas)


def test_auditor_rechaza_prioridad_invalida():
    salida = _salida_valida()
    salida.recommendations[0].priority = "urgentísima"
    auditor = AuditorAgent()
    resultado = auditor.auditar(salida, CONTEXTO)
    assert resultado.aprobado is False
    assert any("Prioridad inválida" in p for p in resultado.afirmaciones_problematicas)


def test_auditor_rechaza_negativa_sin_needs_human():
    salida = _salida_valida()
    salida.summary = "no hay evidencia suficiente"
    salida.needs_human = False
    auditor = AuditorAgent()
    resultado = auditor.auditar(salida, CONTEXTO)
    assert resultado.aprobado is False
    assert any("needs_human" in p for p in resultado.afirmaciones_problematicas)
