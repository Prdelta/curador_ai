"""AnalystAgent — ML.

Predicción a 30 min + nivel de riesgo usando `modeling.forecast` del proyecto base.
No usa el LLM para decidir; solo calcula riesgo sobre los perfiles de material.

Entrada: salida del SensorAgent.
Salida: predicción, nivel de riesgo, motivo.
"""

from __future__ import annotations

from dataclasses import dataclass, asdict
from pathlib import Path
import uuid
from time import perf_counter

from app.config import settings
from app.db import registrar_ejecucion_agente, leer_ultima_medicion
from app.ml.predictor import Predictor


@dataclass
class ResultadoAnalista:
    origen_utc: str
    objetivo_utc: str
    temperatura: float | None
    humedad: float | None
    metodo_temperatura: str
    metodo_humedad: str
    entrenado: bool
    advertencias: list[str]
    riesgo: str
    motivo_riesgo: str
    trace_id: str


class AnalystAgent:
    def __init__(
        self,
        material: str = "papel",
        db_path: Path | None = None,
        config_path: Path | None = None,
        trace_id: str | None = None,
    ):
        self.material = material
        self.db_path = db_path or settings.base_db_path
        self.trace_id = trace_id
        # config_path permite apuntar el Predictor a otra base (p. ej. datos
        # sintéticos de prueba) sin modificar la configuración del proyecto base.
        self.config_path = config_path

    def ejecutar(self) -> ResultadoAnalista:
        trace_id = self.trace_id or str(uuid.uuid4())
        started = perf_counter()
        predictor = Predictor(config_path=self.config_path, material=self.material)
        pred = predictor.ejecutar()

        # Registrar ejecución en agent_runs (si la base existe)
        try:
            input_hash = str(hash(str(leer_ultima_medicion(self.db_path))))
            registrar_ejecucion_agente(
                trace_id=trace_id,
                agente="analyst",
                input_hash=input_hash,
                output=str(pred.riesgo),
                tokens=None,
                latency_ms=int((perf_counter() - started) * 1000),
                modelo="modeling.forecast (proyecto base)",
                estado="ok",
                path=self.db_path,
            )
        except FileNotFoundError:
            pass

        return ResultadoAnalista(
            origen_utc=pred.origen_utc,
            objetivo_utc=pred.objetivo_utc,
            temperatura=pred.temperatura,
            humedad=pred.humedad,
            metodo_temperatura=pred.metodo_temperatura,
            metodo_humedad=pred.metodo_humedad,
            entrenado=pred.entrenado,
            advertencias=pred.advertencias,
            riesgo=pred.riesgo,
            motivo_riesgo=pred.motivo_riesgo,
            trace_id=trace_id,
        )

    def resultado_json(self) -> dict:
        return asdict(self.ejecutar())
