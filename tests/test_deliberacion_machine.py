"""Máquina de estados de deliberación."""

from pathlib import Path
from types import SimpleNamespace

import pytest

from app.db import inicializar_tablas
from app.orchestrator.machine import OrquestadorDeliberacion


def _resultado_curador(ruta="llm", aprobado=True, riesgo="alto", confianza=0.8,
                       citas=None, trace_id="t1", summary="Riesgo documentado"):
    salida = SimpleNamespace(
        risk_level=riesgo,
        confidence=confianza,
        summary=summary,
    )
    return SimpleNamespace(
        ruta=ruta,
        aprobado=aprobado,
        salida=salida,
        citas=list(citas or []),
        trace_id=trace_id,
    )


def _resultado_analista(riesgo="alto", trace_id="t1", entrenado=True,
                        advertencias=None, temperatura=12.0, humedad=32.0,
                        motivo="HR fuera del rango"):
    return SimpleNamespace(
        riesgo=riesgo,
        motivo_riesgo=motivo,
        entrenado=entrenado,
        advertencias=advertencias or [],
        temperatura=temperatura,
        humedad=humedad,
        origen_utc="2026-12-10T00:00:00+00:00",
        objetivo_utc="2026-12-10T00:30:00+00:00",
        trace_id=trace_id,
    )


class _CuradorFalsoInst:
    def __init__(self, resultado):
        self.resultado = resultado

    def consultar(self, pregunta, datos_sensor=None):
        return self.resultado


class _FabricaFalsa:
    def __init__(self, resultados):
        self.resultados = list(resultados)
        self.construcciones = 0

    def __call__(self):
        self.construcciones += 1
        return _CuradorFalsoInst(self.resultados.pop(0))


def test_riesgo_no_alto_no_construye_curador():
    fabrica = _FabricaFalsa([_resultado_curador()])
    orquestador = OrquestadorDeliberacion(curator_factory=fabrica)

    assert orquestador.evaluar(_resultado_analista(riesgo="bajo")) is None
    assert orquestador.evaluar(_resultado_analista(riesgo="medio")) is None
    assert fabrica.construcciones == 0


def test_posiciones_coincidentes_deciden_en_una_ronda(tmp_path):
    db = tmp_path / "mediciones.sqlite3"
    db.touch()
    inicializar_tablas(path=db)

    citas = [{"source": "ICOM-CC", "page": 1, "quote": "Texto válido"}]
    fabrica = _FabricaFalsa([
        _resultado_curador(riesgo="alto", confianza=0.9, citas=citas)
    ])
    orquestador = OrquestadorDeliberacion(
        curator_factory=fabrica, db_path=db
    )

    resultado = orquestador.evaluar(_resultado_analista())

    assert resultado is not None
    assert resultado.veredicto == "decision"
    assert resultado.riesgo_final == "alto"
    assert resultado.needs_human is False
    assert resultado.rondas == 1
    assert fabrica.construcciones == 1


def test_conflicto_se_resuelve_en_ronda_dos(tmp_path):
    db = tmp_path / "mediciones.sqlite3"
    db.touch()
    inicializar_tablas(path=db)

    citas = [{"source": "ICOM-CC", "page": 1, "quote": "Texto válido"}]
    resultados = [
        _resultado_curador(riesgo="bajo", confianza=0.9, citas=citas),
        _resultado_curador(riesgo="alto", confianza=0.95, citas=citas),
    ]
    fabrica = _FabricaFalsa(resultados)
    orquestador = OrquestadorDeliberacion(
        curator_factory=fabrica, db_path=db
    )

    resultado = orquestador.evaluar(_resultado_analista())

    assert resultado.veredicto == "decision"
    assert resultado.rondas == 2


def test_curador_sin_postura_escala_tras_ronda_dos(tmp_path):
    db = tmp_path / "mediciones.sqlite3"
    db.touch()
    inicializar_tablas(path=db)

    resultados = [
        _resultado_curador(ruta="negativa", aprobado=True, riesgo="medio"),
        _resultado_curador(ruta="negativa", aprobado=True, riesgo="medio"),
    ]
    fabrica = _FabricaFalsa(resultados)
    orquestador = OrquestadorDeliberacion(
        curator_factory=fabrica, db_path=db
    )

    resultado = orquestador.evaluar(_resultado_analista())

    assert resultado.veredicto == "escalamiento_humano"
    assert resultado.needs_human is True
    assert resultado.rondas == 2


def test_conflicto_persistente_escala_y_persiste_ambas_rondas(tmp_path):
    db = tmp_path / "mediciones.sqlite3"
    db.touch()
    inicializar_tablas(path=db)

    citas = [{"source": "ICOM-CC", "page": 1, "quote": "Texto válido"}]
    resultados = [
        _resultado_curador(riesgo="bajo", confianza=0.9, citas=citas),
        _resultado_curador(riesgo="bajo", confianza=0.9, citas=citas),
    ]
    fabrica = _FabricaFalsa(resultados)
    orquestador = OrquestadorDeliberacion(
        curator_factory=fabrica, db_path=db
    )

    resultado = orquestador.evaluar(_resultado_analista())

    assert resultado.veredicto == "escalamiento_humano"
    assert resultado.rondas == 2


def test_llm_apagado_escala_sin_excepcion(tmp_path):
    db = tmp_path / "mediciones.sqlite3"
    db.touch()
    inicializar_tablas(path=db)

    resultados = [
        _resultado_curador(ruta="sin_servidor", aprobado=True),
        _resultado_curador(ruta="sin_servidor", aprobado=True),
    ]
    fabrica = _FabricaFalsa(resultados)
    orquestador = OrquestadorDeliberacion(
        curator_factory=fabrica, db_path=db
    )

    resultado = orquestador.evaluar(_resultado_analista())

    assert resultado.veredicto == "escalamiento_humano"
    assert resultado.llm_invocaciones is None
