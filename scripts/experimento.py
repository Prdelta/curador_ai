"""Experimento comparativo: cadena secuencial vs deliberación.

Uso:
    python scripts/experimento.py --modo cadena --escenarios data/conflict_scenarios.jsonl
    python scripts/experimento.py --modo deliberacion --escenarios data/conflict_scenarios.jsonl

Requiere data/conflict_scenarios.jsonl. Funciona sin llama-server (cliente mock).
"""

from __future__ import annotations

import argparse
import json
from datetime import datetime, timezone
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
if str(BASE_DIR) not in __import__("sys").path:
    __import__("sys").path.insert(0, str(BASE_DIR))

from app.orchestrator.experiment import cargar_escenarios, ejecutar_experimento  # noqa: E402


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Experimento comparativo: cadena vs deliberación de agentes"
    )
    parser.add_argument(
        "--modo",
        choices=["cadena", "deliberacion"],
        required=True,
        help="Modo de ejecución del experimento",
    )
    parser.add_argument(
        "--escenarios",
        default="data/conflict_scenarios.jsonl",
        help="Ruta al archivo JSONL de escenarios",
    )
    args = parser.parse_args()

    escenarios = cargar_escenarios(args.escenarios)
    db_path = BASE_DIR / "conservacion_esp32" / "data" / "mediciones.sqlite3"

    resultado = ejecutar_experimento(escenarios, args.modo, db_path)

    # Guardar resultados
    marca = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    salida_dir = BASE_DIR / "data" / "experiments"
    salida_dir.mkdir(parents=True, exist_ok=True)
    salida = salida_dir / f"results_{marca}.json"
    salida.write_text(
        json.dumps(resultado, indent=2, ensure_ascii=False), encoding="utf-8"
    )

    # Resumen en consola (ensure_ascii para cp1252)
    m = resultado["metricas"]
    print("=" * 60)
    print(" EXPERIMENTO: CADENA VS DELIBERACION")
    print("=" * 60)
    print(f"Modo: {resultado['modo']}  |  Cliente: {resultado['cliente']}")
    print(f"Items: {resultado['items']}")
    print(f"Recall de conflicto: {m['recall_conflicto']}")
    print(f"Escalamientos falsos: {m['escalamientos_falsos']}")
    print(f"Invocaciones LLM: {m['invocaciones_llm']}")
    print(f"Latencia p50: {m['latencia_no_llm_ms_p50']} ms")
    print(f"Latencia p95: {m['latencia_no_llm_ms_p95']} ms")
    print(f"Resultados guardados en: {salida}")
    print("=" * 60)


if __name__ == "__main__":
    main()
