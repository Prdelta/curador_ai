"""Predictor a 30 minutos que reutiliza `modeling.forecast` del proyecto base.

No reentrena ni ejecuta el LLM. Solo carga el bundle existente (si lo hay) o
usa persistencia. Toda la lógica determinista vive en `conservacion_esp32`.
"""

from __future__ import annotations

import sys
from dataclasses import dataclass, asdict
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pandas as pd

from app.config import settings

BASE_PROJECT = settings.base_project_dir.resolve()
if str(BASE_PROJECT) not in sys.path:
    sys.path.insert(0, str(BASE_PROJECT))

from conservacion.config import load_config as _load_config_base  # noqa: E402
from conservacion.modeling import forecast as _forecast, load_bundle as _load_bundle  # noqa: E402
from conservacion.storage import read_data  # noqa: E402


@dataclass
class Prediccion:
    origen_utc: str
    objetivo_utc: str
    temperatura: float | None
    humedad: float | None
    metodo_temperatura: str
    metodo_humedad: str
    entrenado: bool
    advertencias: list[str]
    riesgo: str  # "bajo", "medio", "alto"
    motivo_riesgo: str


class Predictor:
    """Predicción a 30 min + nivel de riesgo usando perfiles de material."""

    def __init__(self, config_path: Path | None = None, material: str = "papel"):
        self.config_path = config_path or (BASE_PROJECT / "config.json")
        self.material = material
        self.config = _load_config_base(self.config_path)
        self.bundle = _load_bundle(self.config)

    def _riesgo(self, temperatura: float | None, humedad: float | None) -> tuple[str, str]:
        """Determina el nivel de riesgo según el perfil del material."""
        perfiles = settings.material_profiles
        perfil = perfiles.get(self.material)
        if perfil is None:
            return "bajo", f"No hay perfil de material para '{self.material}'."

        motivos = []
        nivel = "bajo"

        # Temperatura
        t_conf = perfil["temperature_c"]
        if temperatura is not None:
            if temperatura < t_conf["min"] or temperatura > t_conf["max"]:
                nivel = "alto"
                motivos.append(
                    f"temperatura {temperatura:.1f}°C fuera de rango "
                    f"{t_conf['min']}–{t_conf['max']}°C ({t_conf['source']})"
                )

        # Humedad
        h_conf = perfil["humidity_pct"]
        if humedad is not None:
            if humedad < h_conf["min"] or humedad > h_conf["max"]:
                if humedad > h_conf["max"] + 10 or humedad < h_conf["min"] - 10:
                    nivel = "alto"
                elif nivel != "alto":
                    nivel = "medio"
                motivos.append(
                    f"HR {humedad:.1f}% fuera de rango "
                    f"{h_conf['min']}–{h_conf['max']}% ({h_conf['source']})"
                )

        if not motivos:
            motivo = f"Dentro del rango seguro para {self.material} ({perfil['notes']})"
        else:
            motivo = "; ".join(motivos)
        return nivel, motivo

    def ejecutar(self) -> Prediccion:
        ahora = datetime.now(timezone.utc)
        desde = ahora - timedelta(days=14)

        try:
            raw = read_data(self.config["database"], since=desde, until=ahora)
        except (FileNotFoundError, ValueError):
            return Prediccion(
                origen_utc=ahora.isoformat(),
                objetivo_utc=(ahora + timedelta(minutes=30)).isoformat(),
                temperatura=None, humedad=None,
                metodo_temperatura="sin_datos", metodo_humedad="sin_datos",
                entrenado=False, advertencias=["No hay datos reales en SQLite."],
                riesgo="bajo", motivo_riesgo="Sin datos para evaluar riesgo.",
            )

        if raw.empty:
            return Prediccion(
                origen_utc=ahora.isoformat(),
                objetivo_utc=(ahora + timedelta(minutes=30)).isoformat(),
                temperatura=None, humedad=None,
                metodo_temperatura="sin_datos", metodo_humedad="sin_datos",
                entrenado=False, advertencias=["No hay mediciones en la ventana."],
                riesgo="bajo", motivo_riesgo="Sin datos para evaluar riesgo.",
            )

        bundle = self.bundle
        try:
            pred = _forecast(raw, self.config, bundle=bundle, now=ahora)
        except ValueError as exc:
            return Prediccion(
                origen_utc=ahora.isoformat(),
                objetivo_utc=(ahora + timedelta(minutes=30)).isoformat(),
                temperatura=None, humedad=None,
                metodo_temperatura="espera", metodo_humedad="espera",
                entrenado=bundle is not None, advertencias=[str(exc)],
                riesgo="bajo", motivo_riesgo="Predicción no disponible aún.",
            )

        nivel, motivo = self._riesgo(pred["values"]["temperature_c"], pred["values"]["humidity_pct"])

        advertencias = list(pred.get("warnings", []))
        if bundle is None:
            advertencias.append("Usando persistencia (no hay modelo entrenado todavía).")

        return Prediccion(
            origen_utc=pred["origin_utc"],
            objetivo_utc=pred["target_utc"],
            temperatura=pred["values"]["temperature_c"],
            humedad=pred["values"]["humidity_pct"],
            metodo_temperatura=pred["models"]["temperature_c"],
            metodo_humedad=pred["models"]["humidity_pct"],
            entrenado=bundle is not None,
            advertencias=advertencias,
            riesgo=nivel,
            motivo_riesgo=motivo,
        )

    def resultado_json(self) -> dict:
        return asdict(self.ejecutar())
