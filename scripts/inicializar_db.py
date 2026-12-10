"""Inicializa las tablas nuevas de CuradorAI en la base del proyecto base.

No modifica la tabla `measurements`. Solo crea (si no existen):
events, agent_runs, reports, approvals.

Uso:
    python scripts/inicializar_db.py
"""

from __future__ import annotations

import sys
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

from app.config import settings  # noqa: E402
from app.db import inicializar_tablas, resumen_base  # noqa: E402


def main() -> None:
    import argparse

    parser = argparse.ArgumentParser(description="Inicializa tablas nuevas de CuradorAI")
    parser.add_argument("--db", help="Ruta SQLite alternativa (pruebas con datos sintéticos)")
    args = parser.parse_args()

    ruta = Path(args.db) if args.db else settings.base_db_path
    print(f"Base de datos: {ruta}")
    if not ruta.exists():
        print("\nERROR: la base no existe todavía.")
        print("Inicia primero el colector de `conservacion_esp32` para crearla.")
        sys.exit(1)
    inicializar_tablas(ruta)
    resumen = resumen_base(ruta)
    print("Tablas nuevas creadas/verificadas: events, agent_runs, reports, approvals")
    print(f"Mediciones reales en la base: {resumen['filas']}")
    print("La tabla `measurements` no se modificó.")


if __name__ == "__main__":
    main()
