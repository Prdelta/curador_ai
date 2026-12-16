"""Persistencia del contexto de ciclos para reanudar aprobaciones."""

from app.db import (
    inicializar_tablas,
    leer_ciclos_pendientes,
    marcar_ciclo,
    registrar_ciclo,
)


def test_ciclo_roundtrip(tmp_path):
    db = tmp_path / "mediciones.sqlite3"
    db.touch()
    inicializar_tablas(path=db)

    registrar_ciclo("t1", "papel", "alto", "HR alta", '{"summary": "x"}', path=db)
    pendientes = leer_ciclos_pendientes(path=db)

    assert pendientes[0]["trace_id"] == "t1"
    assert pendientes[0]["riesgo"] == "alto"

    marcar_ciclo("t1", "reanudado", path=db)
    assert leer_ciclos_pendientes(path=db) == []
