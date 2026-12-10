"""SensorAgent — determinista.

Lee una ventana de SQLite del proyecto base y devuelve un resumen validado
(datos reales del ESP32) más detección de huecos. No usa el LLM.

Entrada: ventana de tiempo (minutos atrás).
Salida: resumen validado + huecos + última medición.
"""

from __future__ import annotations

from contextlib import closing
from dataclasses import dataclass, asdict
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pandas as pd

from app.db import connect, leer_ultima_medicion, resumen_base
from app.config import settings


@dataclass
class ResumenSensor:
    filas: int
    ultima: dict | None
    primera: str | None
    ultima_recepcion_utc: str | None
    dht_invalido: int
    minutos_con_datos: int
    huecos_minutos: list[dict]  # minutos dentro de la ventana sin datos válidos
    ventana_minutos: int
    fuente: str | None
    estado: str  # "ok", "caducado", "sin_datos"


def _minutos_con_huecos(frame: pd.DataFrame, ventana: timedelta) -> list[dict]:
    """Detecta minutos dentro de la ventana que no tienen datos válidos."""
    if frame.empty:
        return []
    ahora = pd.Timestamp.now(tz="UTC")
    inicio = (ahora - ventana).floor("min")
    # Rejilla completa de minutos en la ventana (alineada al minuto)
    rejilla = pd.date_range(start=inicio, end=ahora.floor("min"), freq="1min", tz="UTC")
    datos = frame.copy()
    datos.index = pd.to_datetime(datos.index, utc=True)
    # Minutos que sí tienen al menos una lectura válida de temperatura o humedad
    validos = datos.dropna(subset=["temperature_c", "humidity_pct"]).index.floor("min").unique()
    validos_set = set(pd.to_datetime(validos, utc=True))
    huecos = []
    for minuto in rejilla:
        if minuto.tz is None:
            minuto = minuto.tz_localize("UTC")
        if minuto not in validos_set:
            huecos.append({"minuto_utc": minuto.isoformat()})
    return huecos


class SensorAgent:
    """Lee la ventana de SQLite y devuelve resumen validado + huecos."""

    def __init__(self, ventana_minutos: int = 60, db_path: Path | None = None):
        self.ventana_minutos = ventana_minutos
        self.db_path = db_path or settings.base_db_path

    def ejecutar(self) -> ResumenSensor:
        ahora = datetime.now(timezone.utc)
        desde = ahora - timedelta(minutes=self.ventana_minutos)

        try:
            base = resumen_base(self.db_path)
            ultima = leer_ultima_medicion(self.db_path)
        except FileNotFoundError:
            return ResumenSensor(
                filas=0, ultima=None, primera=None, ultima_recepcion_utc=None,
                dht_invalido=0, minutos_con_datos=0, huecos_minutos=[],
                ventana_minutos=self.ventana_minutos, fuente=None,
                estado="sin_datos",
            )

        if base["filas"] == 0 or ultima is None:
            return ResumenSensor(
                filas=0, ultima=None, primera=base["primera"],
                ultima_recepcion_utc=None, dht_invalido=base["dht_invalido"],
                minutos_con_datos=0, huecos_minutos=[],
                ventana_minutos=self.ventana_minutos, fuente=None,
                estado="sin_datos",
            )

        # Lectura de la ventana para detectar huecos
        with closing(connect(self.db_path)) as con:
            frame = pd.read_sql_query(
                """SELECT timestamp_utc, temperature_c, humidity_pct, light_raw, pir
                   FROM measurements
                   WHERE (source = 'serial' OR source LIKE 'serial:%')
                     AND timestamp_utc >= ?
                   ORDER BY timestamp_utc, id""",
                con, params=[desde.isoformat()],
            )

        if not frame.empty:
            frame["timestamp_utc"] = pd.to_datetime(frame["timestamp_utc"], utc=True)
            frame = frame.set_index("timestamp_utc").sort_index()

        huecos = _minutos_con_huecos(frame, timedelta(minutes=self.ventana_minutos))
        minutos_con_datos = self.ventana_minutos - len(huecos)

        # Determinar estado
        ultima_ts = pd.to_datetime(ultima["timestamp_utc"], utc=True)
        antiguedad_s = (ahora - ultima_ts).total_seconds()
        estado = "ok"
        if antiguedad_s > 300:  # más de 5 minutos sin datos
            estado = "caducado"

        return ResumenSensor(
            filas=base["filas"],
            ultima=ultima,
            primera=base["primera"],
            ultima_recepcion_utc=ultima["timestamp_utc"],
            dht_invalido=base["dht_invalido"],
            minutos_con_datos=minutos_con_datos,
            huecos_minutos=huecos,
            ventana_minutos=self.ventana_minutos,
            fuente=ultima.get("source"),
            estado=estado,
        )

    def resultado_json(self) -> dict:
        return asdict(self.ejecutar())
