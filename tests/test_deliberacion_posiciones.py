"""Posiciones comunes para la deliberación entre agentes."""

from types import SimpleNamespace

import pytest

from app.orchestrator.adapters import (
    construir_pregunta,
    posicion_analyst,
    posicion_curator,
)


def _analista(riesgo="alto", entrenado=True, advertencias=None):
    return SimpleNamespace(
        riesgo=riesgo,
        motivo_riesgo="HR fuera del rango",
        entrenado=entrenado,
        advertencias=advertencias or [],
        temperatura=12.0,
        humedad=32.0,
        origen_utc="2026-12-10T00:00:00+00:00",
        objetivo_utc="2026-12-10T00:30:00+00:00",
        trace_id="traza-1",
    )


def _resultado_curador(ruta="llm", aprobado=True):
    return SimpleNamespace(
        ruta=ruta,
        aprobado=aprobado,
        salida=SimpleNamespace(
            risk_level="alto",
            confidence=0.8,
            summary="Riesgo documentado",
        ),
        citas=[{"source": "ICOM-CC", "page": 1, "quote": "Texto"}],
        trace_id="traza-1",
    )


def test_posicion_analyst_conserva_datos_de_prediccion():
    pos = posicion_analyst(_analista(), ronda=1)

    assert pos.agente == "analyst"
    assert pos.riesgo == "alto"
    assert pos.confianza == pytest.approx(0.8)
    assert pos.trace_id == "traza-1"
    assert pos.evidencia[0]["temperatura"] == 12.0
    assert pos.evidencia[0]["humedad"] == 32.0


def test_advertencias_degradan_confianza_sin_cambiar_riesgo():
    pos = posicion_analyst(_analista(), advertencias_sensor=["hueco"], ronda=1)

    assert pos.riesgo == "alto"
    assert pos.confianza == pytest.approx(0.7)


def test_confianza_analyst_se_limita_a_cero():
    pos = posicion_analyst(
        _analista(entrenado=False, advertencias=["a", "b", "c"]),
        advertencias_sensor=["d"],
        ronda=1,
    )

    assert pos.confianza == 0.0


def test_posicion_curator_valida_usa_salida_y_citas():
    pos = posicion_curator(_resultado_curador(), ronda=2)

    assert pos.agente == "curator"
    assert pos.riesgo == "alto"
    assert pos.confianza == pytest.approx(0.8)
    assert pos.ronda == 2
    assert pos.evidencia[0]["source"] == "ICOM-CC"


def test_curator_sin_postura_devuelve_none():
    assert posicion_curator(_resultado_curador(ruta="negativa"), ronda=1) is None
    assert posicion_curator(_resultado_curador(aprobado=False), ronda=1) is None


def test_pregunta_contraejemplo_es_determinista():
    q = construir_pregunta("papel", "HR baja", contraejemplo=True)

    assert q == (
        "Evidencia documental sobre riesgo alto de papel: HR baja "
        "¿Qué evidencia contradice o limita esta alerta?"
    )


def test_pregunta_normal_es_determinista():
    assert construir_pregunta("papel", "HR baja") == (
        "Evidencia documental sobre riesgo alto de papel: HR baja"
    )
