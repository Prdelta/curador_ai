"""Informe diario v1 (Sección 3.3 y Semana 3 del plan).

Genera Markdown a partir de los eventos reales del día y lo guarda en
`data/reports/` (o en `--salida` para pruebas aisladas).

Uso:
    python scripts/informe_diario.py
    python scripts/informe_diario.py --fecha 2026-11-20 --db ... --salida ...
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

from app.agents.reporter import generar_informe  # noqa: E402
from app.tools.actions import create_report  # noqa: E402


def main() -> None:
    parser = argparse.ArgumentParser(description="Informe diario de CuradorAI")
    parser.add_argument("--fecha", help="Fecha UTC YYYY-MM-DD (por defecto, hoy)")
    parser.add_argument("--db", help="Ruta SQLite alternativa")
    parser.add_argument("--salida", help="Directorio de informes (pruebas aisladas)")
    args = parser.parse_args()

    contenido = generar_informe(args.fecha, Path(args.db) if args.db else None)
    resultado = create_report(
        contenido, fecha=args.fecha,
        directorio=Path(args.salida) if args.salida else None,
    )
    if not resultado.get("guardado"):
        print(f"No se pudo guardar el informe: {resultado}")
        sys.exit(1)
    print(f"Informe guardado en: {resultado['ruta']}")
    print("\n" + "=" * 60)
    print("\n".join(contenido.splitlines()[:14]))


if __name__ == "__main__":
    main()
