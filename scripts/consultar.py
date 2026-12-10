"""Consulta al CuratorAgent con RAG y citas (camino lento).

Sin llama-server: si la recuperación es débil, devuelve la negativa
determinista igualmente. Si es fuerte pero el servidor está apagado, devuelve
también la negativa indicando el error (nunca inventa una respuesta).

Uso:
    python scripts/consultar.py "¿Qué humedad necesita el papel?"
    python scripts/consultar.py "¿Qué riesgo hay?" --material papel --con-datos
    python scripts/consultar.py "..." --json
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

from app.agents.curator import CuratorAgent  # noqa: E402
from app.config import settings  # noqa: E402
from app.rag.embeddings import Embedder  # noqa: E402
from app.rag.retriever import Retriever  # noqa: E402
from app.rag.store import VectorStore  # noqa: E402


def _datos_del_ciclo(material: str) -> dict | None:
    """Ejecuta el camino rápido y devuelve medición + estimación para el prompt."""
    from app.agents.analyst import AnalystAgent
    from app.agents.sensor import SensorAgent

    sensor = SensorAgent().ejecutar()
    analista = AnalystAgent(material=material).ejecutar()
    return {
        "medicion": {
            "estado": sensor.estado,
            "temperatura_c": sensor.ultima.get("temperature_c") if sensor.ultima else None,
            "humedad_pct": sensor.ultima.get("humidity_pct") if sensor.ultima else None,
            "fuente": sensor.fuente,
            "minutos_con_datos": sensor.minutos_con_datos,
            "huecos": len(sensor.huecos_minutos),
        },
        "estimacion": {
            "temperatura_c": analista.temperatura,
            "humedad_pct": analista.humedad,
            "metodo_temperatura": analista.metodo_temperatura,
            "metodo_humedad": analista.metodo_humedad,
            "riesgo": analista.riesgo,
            "motivo": analista.motivo_riesgo,
        },
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Consulta RAG al CuradorAgent")
    parser.add_argument("pregunta", help="Pregunta en lenguaje natural")
    parser.add_argument("--material", default="papel")
    parser.add_argument("--vectorstore", default=str(settings.vectorstore_dir))
    parser.add_argument("--con-datos", action="store_true",
                        help="Incluye medición y estimación del ciclo determinista")
    parser.add_argument("--json", action="store_true", help="Salida JSON")
    args = parser.parse_args()

    store = VectorStore(Path(args.vectorstore))
    if store.tamano() == 0:
        print("El vector store está vacío. Ejecuta primero `python scripts/ingest.py` "
              "con los PDFs en data/documents/.")
        sys.exit(1)

    embedder = Embedder(settings.embedding_model)
    retriever = Retriever(store, embedder)
    curador = CuratorAgent(retriever, material=args.material)

    datos = _datos_del_ciclo(args.material) if args.con_datos else None
    resultado = curador.consultar(args.pregunta, datos_sensor=datos)

    if args.json:
        print(json.dumps(resultado.to_dict(), ensure_ascii=True, indent=2))
        return

    print("=" * 60)
    print(" CURADOR — RESPUESTA CON CITAS")
    print("=" * 60)
    print(f"Pregunta: {args.pregunta}")
    print(f"Ruta: {resultado.ruta}  |  Aprobada por auditoría: {resultado.aprobado}")
    print(f"\nRiesgo: {resultado.salida.risk_level}")
    print(f"Resumen: {resultado.salida.summary}")
    print(f"Confianza: {resultado.salida.confidence:.2f}  |  ¿Needs human?: {resultado.salida.needs_human}")
    if resultado.salida.evidence:
        print("\nEvidencia:")
        for ev in resultado.salida.evidence:
            print(f"  - {ev.source}, p.{ev.page}: \"{ev.quote}\"")
    if resultado.salida.recommendations:
        print("\nRecomendaciones:")
        for rec in resultado.salida.recommendations:
            print(f"  - [{rec.priority}] {rec.action} (plazo: {rec.deadline}, "
                  f"humano: {rec.requires_human})")
    if resultado.motivos_auditoria:
        print("\nAuditoría:")
        for motivo in resultado.motivos_auditoria:
            print(f"  - {motivo}")
    if resultado.error:
        print(f"\nError del modelo: {resultado.error}")


if __name__ == "__main__":
    main()
