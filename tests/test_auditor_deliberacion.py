"""Reglas deterministas del auditor de deliberación."""

import pytest

from app.orchestrator.auditor_deliberacion import AuditorDeliberacion
from app.orchestrator.posicion import Posicion


def _pos(agente="analyst", riesgo="alto", confianza=0.8, evidencia=None):
    if evidencia is None:
        evidencia = [{"source": "ICOM-CC", "page": 1}] if agente == "curator" else []
    return Posicion(
        agente=agente,
        riesgo=riesgo,
        confianza=confianza,
        motivo="motivo",
        evidencia=evidencia,
        trace_id="t1",
        ronda=1,
    )


def test_alto_contra_bajo_es_conflicto():
    revision = AuditorDeliberacion().auditar(
        _pos("analyst", "alto"), _pos("curator", "bajo")
    )

    assert revision.conflicto is True
    assert "R1_riesgo_divergente" in revision.motivos


def test_alto_contra_medio_no_es_divergencia():
    revision = AuditorDeliberacion().auditar(
        _pos("analyst", "alto"), _pos("curator", "medio")
    )

    assert revision.conflicto is False
    assert revision.motivos == []


def test_baja_confianza_obliga_a_otra_ronda():
    revision = AuditorDeliberacion().auditar(
        _pos("analyst", "alto"), _pos("curator", "medio", confianza=0.39)
    )

    assert revision.conflicto is True
    assert "R2_confianza_debil:curator" in revision.motivos


def test_curador_sin_postura_obliga_a_otra_ronda():
    revision = AuditorDeliberacion().auditar(_pos("analyst", "alto"), None)

    assert revision.conflicto is True
    assert revision.motivos == ["sin_postura_documental"]


def test_curador_sin_evidencia_es_conflicto():
    revision = AuditorDeliberacion().auditar(
        _pos("analyst", "alto"), _pos("curator", "alto", evidencia=[])
    )

    assert revision.conflicto is True
    assert "R3_sin_evidencia" in revision.motivos


def test_umbral_confianza_es_estricto():
    revision = AuditorDeliberacion(umbral_confianza=0.4).auditar(
        _pos("analyst", "alto", confianza=0.4),
        _pos("curator", "alto", confianza=0.4),
    )

    assert revision.conflicto is False


def test_riesgo_desconocido_no_se_trata_como_bajo():
    with pytest.raises(ValueError, match="Riesgo desconocido"):
        AuditorDeliberacion().auditar(
            _pos("analyst", "indeterminado"), _pos("curator", "bajo")
        )
