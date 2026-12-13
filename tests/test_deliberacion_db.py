"""Trazabilidad de deliberaciones en SQLite."""

import json

import pytest

from app.db import (
    inicializar_tablas,
    leer_ultima_deliberacion,
    leer_deliberaciones,
    registrar_deliberacion,
)


def _inicializar_con_rondas(tmp_path, rondas):
    db = tmp_path / "mediciones.sqlite3"
    db.touch()
    inicializar_tablas(path=db)
    for ronda, agente, posicion, veredicto in rondas:
        registrar_deliberacion(
            "t1", ronda, agente, posicion, veredicto, path=db
        )
    return db


def test_roundtrip_json_unicode(tmp_path):
    db = tmp_path / "mediciones.sqlite3"
    db.touch()
    inicializar_tablas(path=db)

    posicion = {"motivo": "HR baja", "página": 1}
    registrar_deliberacion(
        "trace-1", 1, "curator", posicion, "conflicto", path=db
    )

    ultima = leer_ultima_deliberacion(path=db)
    assert ultima["trace_id"] == "trace-1"
    assert ultima["rondas"][0]["posicion"] == posicion
    assert ultima["rondas"][0]["veredicto"] == "conflicto"


def test_filtro_por_trace_id(tmp_path):
    db = tmp_path / "mediciones.sqlite3"
    db.touch()
    inicializar_tablas(path=db)

    registrar_deliberacion("a", 1, "auditor", None, "inicio", path=db)
    registrar_deliberacion("b", 1, "auditor", None, "inicio", path=db)

    resultados = leer_deliberaciones(trace_id="a", path=db)
    assert [f["trace_id"] for f in resultados] == ["a"]


def test_ultima_deliberacion_por_origen(tmp_path):
    db = tmp_path / "mediciones.sqlite3"
    db.touch()
    inicializar_tablas(path=db)

    _inicializar_con_rondas(tmp_path, [(1, "curator", {}, None)])

    ultima = leer_ultima_deliberacion(path=db)
    assert ultima["trace_id"] == "t1"
    assert len(ultima["rondas"]) == 1
    assert ultima["rondas"][0]["agente"] == "curator"


def test_ultima_deliberacion_sin_base_devuelve_none(tmp_path):
    assert leer_ultima_deliberacion(path=tmp_path / "no_existe.sqlite3") is None


def test_metricas_no_afectan_mediciones(tmp_path):
    """El DDL de deliberaciones no referencia measurements del proyecto base."""
    db = tmp_path / "mediciones.sqlite3"
    db.touch()
    inicializar_tablas(path=db)

    import sqlite3

    con = sqlite3.connect(str(db))
    tablas = {
        row[0]
        for row in con.execute(
            "SELECT name FROM sqlite_master WHERE type='table'"
        ).fetchall()
    }
    con.close()
    assert "deliberaciones" in tablas
    assert "measurements" not in tablas
