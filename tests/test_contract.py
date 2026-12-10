"""Pruebas de contrato del esquema del Curador (Contrato 5.1 del plan)."""

from __future__ import annotations

from app.llm.schemas import CuradorOutput, Evidence, Recommendation


def test_curador_output_valido():
    """Un salida válida del Curador debe aceptar el esquema Pydantic."""
    salida = CuradorOutput(
        risk_level="medio",
        summary="La HR está por encima del rango seguro para el papel.",
        evidence=[
            Evidence(source="ICOM-CC", page=12, quote="HR 40-60 % para papel.")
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
    assert salida.risk_level == "medio"
    assert 0.0 <= salida.confidence <= 1.0
    assert salida.needs_human is True
    assert len(salida.evidence) == 1
    assert salida.evidence[0].source == "ICOM-CC"


def test_confianza_rango():
    """La confianza debe estar entre 0 y 1."""
    try:
        CuradorOutput(
            risk_level="bajo",
            summary="ok",
            evidence=[],
            recommendations=[],
            confidence=1.5,  # inválido
            needs_human=False,
        )
    except Exception:
        return
    raise AssertionError("La confianza fuera de rango no debería ser válida")
