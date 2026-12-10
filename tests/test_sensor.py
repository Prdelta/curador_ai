"""Pruebas del SensorAgent con una base SQLite temporal.

No usa datos reales ni la base del proyecto base: crea una base temporal con la
misma estructura de `measurements` y la borra al terminar.
"""

from __future__ import annotations

import sqlite3
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

from app.agents.sensor import SensorAgent


def _crear_base_temporal(tmp_path: Path, con_datos: bool = True) -> Path:
    db = tmp_path / "mediciones.sqlite3"
    con = sqlite3.connect(str(db))
    con.execute("""CREATE TABLE metadata (key TEXT PRIMARY KEY, value TEXT NOT NULL)""")
    con.execute("INSERT INTO metadata VALUES ('dataset_id', ?)", (str(uuid.uuid4()),))
    con.execute("""CREATE TABLE measurements (
        id INTEGER PRIMARY KEY, timestamp_utc TEXT NOT NULL,
        temperature_c REAL, humidity_pct REAL,
        light_raw INTEGER NOT NULL CHECK(light_raw IN (0,1)),
        pir INTEGER NOT NULL CHECK(pir IN (0,1)),
        uptime_ms INTEGER, seq INTEGER, source TEXT NOT NULL)""")
    if con_datos:
        ahora = datetime.now(timezone.utc)
        for i in range(30):
            ts = ahora - timedelta(minutes=30 - i)
            con.execute(
                "INSERT INTO measurements VALUES (NULL,?,?,?,?,?,?,?,?)",
                (ts.isoformat(timespec="microseconds"), 22.0 + i * 0.01,
                 50.0 + i * 0.1, 0, 0, None, None, "serial:COM3"),
            )
    con.commit()
    con.close()
    return db


def test_sensor_sin_base_devuelve_sin_datos(tmp_path):
    db = tmp_path / "no_existe.sqlite3"
    agent = SensorAgent(ventana_minutos=30, db_path=db)
    resultado = agent.ejecutar()
    assert resultado.estado == "sin_datos"
    assert resultado.filas == 0
    assert resultado.ultima is None


def test_sensor_con_datos_reales(tmp_path):
    db = _crear_base_temporal(tmp_path, con_datos=True)
    agent = SensorAgent(ventana_minutos=30, db_path=db)
    resultado = agent.ejecutar()
    assert resultado.filas == 30
    assert resultado.ultima is not None
    assert resultado.ultima["source"] == "serial:COM3"
    assert resultado.estado in ("ok", "caducado")
    assert resultado.ventana_minutos == 30
    # 30 muestras en 30 minutos: no debería haber huecos grandes
    assert resultado.minutos_con_datos >= 25


def test_sensor_base_vacia(tmp_path):
    db = _crear_base_temporal(tmp_path, con_datos=False)
    agent = SensorAgent(ventana_minutos=30, db_path=db)
    resultado = agent.ejecutar()
    assert resultado.filas == 0
    assert resultado.estado == "sin_datos"
