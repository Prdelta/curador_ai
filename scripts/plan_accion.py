"""Plan + acción con aprobación humana (Sección 3.3 del plan).

Flujo:
    riesgo (Sensor/Analyst o --riesgo) -> PlannerAgent -> ExecutorAgent
    si hay acciones físicas: se crea una solicitud en `approvals` y esas tareas
    quedan pendientes hasta que una persona ejecute `scripts/aprobar.py`.

Reutilizar el mismo `--trace-id` tras aprobar permite reanudar el plan: el
ExecutorAgent encontrará la aprobación y ejecutará la tarea.

Uso:
    python scripts/plan_accion.py
    python scripts/plan_accion.py --db ... --config ... --material papel
    python scripts/plan_accion.py --riesgo alto --motivo "T 27 C, HR 72 %" --json
    python scripts/plan_accion.py --curador-json salida.json --trace-id <id>
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

from app.agents.executor import ExecutorAgent  # noqa: E402
from app.agents.planner import PlannerAgent  # noqa: E402
from app.llm.schemas import CuradorOutput  # noqa: E402


def main() -> None:
    parser = argparse.ArgumentParser(description="Plan de acción + ejecución segura")
    parser.add_argument("--db", help="Ruta SQLite (pruebas sintéticas)")
    parser.add_argument("--config", help="Ruta config.json (pruebas sintéticas)")
    parser.add_argument("--vectorstore", help="Ruta del vector store")
    parser.add_argument("--reportes", help="Directorio de informes (pruebas aisladas)")
    parser.add_argument("--material", default="papel")
    parser.add_argument("--riesgo", choices=["bajo", "medio", "alto"],
                        help="Forzar nivel de riesgo (no ejecuta Sensor/Analyst)")
    parser.add_argument("--motivo", default="")
    parser.add_argument("--curador-json", help="JSON con la salida auditada del Curador")
    parser.add_argument("--trace-id", help="Reanudar un plan anterior")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()

    db_path = Path(args.db) if args.db else None
    config_path = Path(args.config) if args.config else None

    riesgo, motivo = args.riesgo, args.motivo
    if riesgo is None:
        from app.agents.analyst import AnalystAgent
        from app.agents.sensor import SensorAgent

        sensor = SensorAgent(db_path=db_path).ejecutar()
        analista = AnalystAgent(
            material=args.material, db_path=db_path, config_path=config_path
        ).ejecutar()
        riesgo, motivo = analista.riesgo, analista.motivo_riesgo
        if not motivo:
            motivo = f"Sensor {sensor.estado}, {sensor.filas} mediciones."

    salida = None
    if args.curador_json:
        datos = json.loads(Path(args.curador_json).read_text(encoding="utf-8"))
        salida = CuradorOutput.model_validate(datos)

    plan = PlannerAgent(material=args.material).planificar(
        riesgo=riesgo, motivo=motivo, salida=salida, trace_id=args.trace_id
    )

    contexto = {
        "db_path": str(db_path) if db_path else None,
        "config_path": str(config_path) if config_path else None,
        "vectorstore": args.vectorstore,
        "directorio": args.reportes,
    }
    ejecucion = ExecutorAgent(db_path=db_path, context=contexto).ejecutar(plan)

    if args.json:
        print(json.dumps({"plan": plan.model_dump(), "ejecucion": ejecucion.to_dict()},
                         ensure_ascii=True, indent=2))
        return

    print("=" * 66)
    print(" PLAN DE ACCIÓN")
    print("=" * 66)
    print(f"trace_id: {plan.trace_id}")
    print(f"Objetivo: {plan.objetivo}  |  Riesgo: {riesgo}")
    print(f"Motivo: {motivo}")
    print(f"\nTareas ({len(plan.tareas)}):")
    for tarea in plan.tareas:
        marca = " [APROBACIÓN HUMANA]" if tarea.requires_approval else ""
        print(f"  {tarea.id}. {tarea.tool}{marca} — {tarea.reason}")
    print(f"\nResultados: {ejecucion.resumen['estados']}")
    for r in ejecucion.resultados:
        extra = f" (aprobación #{r.aprobacion_id})" if r.aprobacion_id else ""
        print(f"  {r.id} {r.tool}: {r.estado}{extra} — {r.detalle}")

    pendientes = [r for r in ejecucion.resultados
                  if r.estado == "pendiente_aprobacion" and r.aprobacion_id]
    if pendientes:
        print("\nACCIONES PENDIENTES DE APROBACIÓN:")
        for r in pendientes:
            print(f"  - Solicitud #{r.aprobacion_id} ({r.tool})")
        print("  Aprobar: python scripts/aprobar.py --id <n> --decision aprobado --por <tu nombre>")
        print(f"  Reanudar: python scripts/plan_accion.py --trace-id {plan.trace_id} "
              f"--riesgo {riesgo} --db ... --config ...")


if __name__ == "__main__":
    main()
