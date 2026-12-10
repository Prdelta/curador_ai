"""Ciclo de monitoreo — camino rápido determinista (Sección 3.3 del plan).

SensorAgent -> AnalystAgent -> ¿riesgo?
    no -> fin
    sí -> registrar evento (alerta) para que el camino lento lo retome

No usa el LLM: es el camino rápido, determinista y de baja latencia.
El camino lento (Curador + Auditor) se ejecuta cuando hay riesgo y el
servidor LLM está disponible.

Uso:
    python scripts/ciclo.py
    python scripts/ciclo.py --material papel --ventana 60
    python scripts/ciclo.py --json
"""

from __future__ import annotations

import argparse
import json
import sys
from dataclasses import asdict
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

from app.agents.sensor import SensorAgent  # noqa: E402
from app.agents.analyst import AnalystAgent  # noqa: E402
from app.db import registrar_evento, EVENT_ALERTA, EVENT_AGENTE, SEVERIDAD_INFO, SEVERIDAD_ADVERTENCIA  # noqa: E402


def main() -> None:
    parser = argparse.ArgumentParser(description="Ciclo de monitoreo determinista de CuradorAI")
    parser.add_argument("--material", default="papel", help="Perfil de material (papel, textil, ...)")
    parser.add_argument("--ventana", type=int, default=60, help="Ventana del sensor en minutos")
    parser.add_argument("--db", help="Ruta SQLite alternativa (pruebas con datos sintéticos)")
    parser.add_argument("--config", help="Ruta config.json alternativa (pruebas con datos sintéticos)")
    parser.add_argument("--json", action="store_true", help="Salida JSON")
    args = parser.parse_args()

    db_path = Path(args.db) if args.db else None
    config_path = Path(args.config) if args.config else None
    sensor = SensorAgent(ventana_minutos=args.ventana, db_path=db_path).ejecutar()
    analista = AnalystAgent(
        material=args.material, db_path=db_path, config_path=config_path
    ).ejecutar()

    # Registrar eventos en la base (si existe)
    registrado = True
    try:
        # Registrar el paso del agente sensor
        registrar_evento(
            tipo=EVENT_AGENTE, severidad=SEVERIDAD_INFO, agente="sensor",
            payload=json.dumps({"estado": sensor.estado, "filas": sensor.filas}, ensure_ascii=False),
            trace_id=analista.trace_id, path=db_path,
        )
        # Si hay riesgo medio o alto, registrar alerta
        if analista.riesgo in ("medio", "alto"):
            registrar_evento(
                tipo=EVENT_ALERTA,
                severidad=SEVERIDAD_ADVERTENCIA if analista.riesgo == "medio" else "error",
                agente="analyst",
                payload=json.dumps({
                    "riesgo": analista.riesgo,
                    "motivo": analista.motivo_riesgo,
                    "temperatura": analista.temperatura,
                    "humedad": analista.humedad,
                }, ensure_ascii=False),
                trace_id=analista.trace_id, path=db_path,
            )
    except FileNotFoundError:
        registrado = False

    if args.json:
        print(json.dumps({
            "sensor": asdict(sensor),
            "analista": asdict(analista),
            "eventos_registrados": registrado,
        }, ensure_ascii=False, indent=2, default=str))
        return

    print("=" * 60)
    print(" CICLO DE MONITOREO — CAMINO RÁPIDO")
    print("=" * 60)
    print(f"Material: {args.material}  |  Ventana: {args.ventana} min")
    print(f"\n[SensorAgent] estado={sensor.estado} filas={sensor.filas} "
          f"minutos_con_datos={sensor.minutos_con_datos} huecos={len(sensor.huecos_minutos)}")
    if sensor.ultima:
        print(f"  última: T={sensor.ultima.get('temperature_c')} °C  "
              f"HR={sensor.ultima.get('humidity_pct')} %  "
              f"fuente={sensor.ultima.get('source')}")
    print(f"\n[AnalystAgent] riesgo={analista.riesgo}")
    print(f"  motivo: {analista.motivo_riesgo}")
    print(f"  predicción 30 min: T={analista.temperatura} °C  HR={analista.humedad} %")
    print(f"  métodos: T={analista.metodo_temperatura}  HR={analista.metodo_humedad}")
    print(f"  entrenado: {analista.entrenado}")
    for adv in analista.advertencias:
        print(f"  aviso: {adv}")
    print(f"\n  trace_id: {analista.trace_id}")
    if not registrado:
        print("  (la base del proyecto base aún no existe: no se registraron eventos)")
    if analista.riesgo in ("medio", "alto"):
        print("  >> RIESGO DETECTADO: el camino lento (CuratorAgent) debe explicarlo con citas.")


if __name__ == "__main__":
    main()
