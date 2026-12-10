"""Aprueba o rechaza una acción propuesta por el PlannerAgent (HITL).

Uso:
    python scripts/aprobar.py --listar --db ...
    python scripts/aprobar.py --id 3 --decision aprobado --por "María" --db ...
    python scripts/aprobar.py --id 3 --decision rechazado --por "María" --db ...
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

from app.db import listar_aprobaciones, resolver_aprobacion  # noqa: E402


def main() -> None:
    parser = argparse.ArgumentParser(description="Aprobación humana de acciones")
    parser.add_argument("--db", help="Ruta SQLite")
    parser.add_argument("--id", type=int, help="ID de la solicitud")
    parser.add_argument("--decision", choices=["aprobado", "rechazado"])
    parser.add_argument("--por", default="usuario", help="Quién decide")
    parser.add_argument("--listar", action="store_true")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()

    ruta = Path(args.db) if args.db else None

    if args.listar:
        filas = listar_aprobaciones(path=ruta)
        if args.json:
            print(json.dumps(filas, ensure_ascii=False, indent=2))
            return
        if not filas:
            print("No hay solicitudes de aprobación.")
            return
        for fila in filas:
            print(f"#{fila['id']} [{fila['status']}] {fila['action']} "
                  f"(solicitado por {fila['requested_by']})")
        return

    if args.id is None or args.decision is None:
        parser.error("Se requieren --id y --decision (o --listar)")

    actualizado = resolver_aprobacion(args.id, args.decision, args.por, path=ruta)
    if not actualizado:
        print(f"No se pudo resolver la solicitud #{args.id} "
              "(no existe o ya estaba resuelta).")
        sys.exit(1)
    print(f"Solicitud #{args.id} -> {args.decision} por {args.por}.")


if __name__ == "__main__":
    main()
