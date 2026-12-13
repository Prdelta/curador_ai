"""Experimento comparativo: cadena vs deliberación."""

import json
import tempfile
from pathlib import Path

import pytest

from app.orchestrator.experiment import (
    ejecutar_experimento,
    cargar_escenarios,
)


def _escenario(id_, riesgo_analyst, curator_rondas, esperado):
    return {
        "id": id_,
        "material": "papel",
        "riesgo_analyst": riesgo_analyst,
        "motivo_analyst": "HR fuera del rango",
        "curator_rondas": curator_rondas,
        "esperado": esperado,
    }


def _resultado_curador(riesgo, confianza=0.9, ruta="llm", aprobado=True,
                       citas=None):
    return {
        "ruta": ruta,
        "aprobado": aprobado,
        "salida": {
            "risk_level": riesgo,
            "confidence": confianza,
            "summary": "x",
        },
        "citas": citas or [{"source": "ICOM-CC", "page": 1, "quote": "Texto"}],
        "trace_id": "t1",
    }


def test_cargar_escenarios_validos(tmp_path):
    p = tmp_path / "escenarios.jsonl"
    p.write_text(
        json.dumps(_escenario("e1", "alto", [], "decision_r1"),
                   ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    datos = cargar_escenarios(p)
    assert len(datos) == 1
    assert datos[0]["id"] == "e1"


def test_cargar_escenario_mal_formado_falla(tmp_path):
    p = tmp_path / "escenarios.jsonl"
    p.write_text("{no es json valido}\n", encoding="utf-8")
    with pytest.raises(ValueError):
        cargar_escenarios(p)


def test_modo_cadena_una_sola_consulta(tmp_path):
    escenario = _escenario(
        "e1", "alto",
        [_resultado_curador("alto")],
        "decision_r1",
    )
    resultado = ejecutar_experimento(
        [escenario], modo="cadena", db_path=tmp_path / "db.sqlite3"
    )

    assert resultado["cliente"] == "mock"
    assert resultado["modo"] == "cadena"
    detalle = resultado["detalles"][0]
    assert detalle["consultas_curador"] == 1
    assert detalle["veredicto"] == "decision"


def test_modo_deliberacion_dos_consultas_en_conflicto(tmp_path):
    escenario = _escenario(
        "e1", "alto",
        [
            _resultado_curador("bajo"),   # conflicto con Analyst alto
            _resultado_curador("alto"),   # convergencia en ronda 2
        ],
        "decision_r2",
    )
    resultado = ejecutar_experimento(
        [escenario], modo="deliberacion", db_path=tmp_path / "db.sqlite3"
    )

    detalle = resultado["detalles"][0]
    assert detalle["consultas_curador"] == 2
    assert detalle["veredicto"] == "decision"


def test_metricas_recall_y_escalamientos_falsos(tmp_path):
    escenarios = [
        _escenario("e1", "alto",
                   [_resultado_curador("bajo"), _resultado_curador("alto")],
                   "decision_r2"),  # conflicto detectado y resuelto
        _escenario("e2", "alto",
                   [_resultado_curador("bajo"), _resultado_curador("bajo")],
                   "escalamiento"),  # conflicto detectado y escalado
        _escenario("e3", "bajo",
                   [_resultado_curador("bajo")],
                   "decision_r1"),  # sin conflicto, no debe escalar
    ]
    resultado = ejecutar_experimento(
        escenarios, modo="deliberacion", db_path=tmp_path / "db.sqlite3"
    )

    metricas = resultado["metricas"]
    assert metricas["recall_conflicto"] == 1.0  # 2/2 conflictos detectados
    assert metricas["escalamientos_falsos"] == 0  # e3 no escaló
    assert metricas["invocaciones_llm"] == 4  # 2 consultas × 2 escenarios de conflicto


def test_escenario_sin_respuesta_mock_falla_explicitamente(tmp_path):
    """Si la máquina pide más rondas de las declaradas, falla explícito."""
    escenario = _escenario(
        "e1", "alto",
        [_resultado_curador("bajo")],  # solo 1 ronda, pero se necesita 2
        "decision_r2",
    )
    with pytest.raises(AssertionError, match="sin respuesta mock"):
        ejecutar_experimento(
            [escenario], modo="deliberacion", db_path=tmp_path / "db.sqlite3"
        )


def test_salida_incluye_detalles_por_escenario(tmp_path):
    escenario = _escenario(
        "e1", "alto",
        [_resultado_curador("alto")],
        "decision_r1",
    )
    resultado = ejecutar_experimento(
        [escenario], modo="cadena", db_path=tmp_path / "db.sqlite3"
    )

    assert len(resultado["detalles"]) == 1
    assert resultado["detalles"][0]["id"] == "e1"
    assert resultado["detalles"][0]["riesgo_analyst"] == "alto"
    assert resultado["detalles"][0]["esperado"] == "decision_r1"
