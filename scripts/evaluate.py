"""Evaluación del set dorado (Sección 8 del plan).

Carga `data/golden_set/golden.jsonl`, ejecuta cada pregunta contra el sistema
(Curador + Auditor) y calcula métricas. Guarda resultados en
`data/golden_set/results_<fecha>.json`.

Sin llama-server, este script valida la estructura y las métricas de negativa
correcta (los ítems fuera de alcance deben responderse con "no hay evidencia
suficiente"). Con llama-server, ejecuta la consulta real.

Uso:
    python scripts/evaluate.py
    python scripts/evaluate.py --modo estructura   # solo valida el set
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

from app.config import settings  # noqa: E402
from app.agents.curator import NEGATIVA, CuratorAgent  # noqa: E402
from app.rag.embeddings import Embedder  # noqa: E402
from app.rag.retriever import Retriever  # noqa: E402
from app.rag.store import VectorStore  # noqa: E402

GOLDEN_PATH = settings.golden_set_dir / "golden.jsonl"
RESULTADOS_DIR = settings.golden_set_dir


def cargar_golden() -> list[dict]:
    if not GOLDEN_PATH.exists():
        raise FileNotFoundError(f"No existe el set dorado: {GOLDEN_PATH}")
    items = []
    for line in GOLDEN_PATH.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line:
            items.append(json.loads(line))
    return items


def validar_estructura(items: list[dict]) -> list[str]:
    """Valida que cada ítem tenga los campos obligatorios."""
    errores = []
    requeridos = ("id", "question", "expected_answer", "expected_sources", "category")
    for i, item in enumerate(items, 1):
        for campo in requeridos:
            if campo not in item:
                errores.append(f"Ítem {i}: falta campo '{campo}'")
        if item.get("category") not in (
            "factual", "diagnostico", "recomendacion", "fuera_de_alcance"
        ):
            errores.append(f"Ítem {i} ({item.get('id')}): categoría inválida")
    ids = [item.get("id") for item in items]
    if len(ids) != len(set(ids)):
        errores.append("Hay IDs duplicados en el set dorado")
    return errores


def evaluar_negativas(items: list[dict]) -> dict:
    """Las preguntas fuera de alcance deben esperar 'no hay evidencia suficiente'."""
    negativas = [item for item in items if item["category"] == "fuera_de_alcance"]
    correctas = sum(
        1 for item in negativas
        if "no hay evidencia suficiente" in item["expected_answer"].lower()
    )
    return {
        "total": len(negativas),
        "correctas": correctas,
        "tasa": round(correctas / len(negativas), 3) if negativas else 0.0,
    }


def resumen_por_categoria(items: list[dict]) -> dict:
    conteo: dict[str, int] = {}
    for item in items:
        conteo[item["category"]] = conteo.get(item["category"], 0) + 1
    return conteo


def evaluar_sistema(items: list[dict]) -> dict:
    """Ejecuta cada pregunta contra el CuratorAgent y calcula métricas locales."""
    store = VectorStore(settings.vectorstore_dir)
    if store.tamano() == 0:
        print("\nERROR: el vector store está vacío.")
        print("Ejecuta primero `python scripts/ingest.py` con los PDFs reales.")
        sys.exit(1)

    retriever = Retriever(store, Embedder(settings.embedding_model))
    curador = CuratorAgent(retriever)

    detalle: list[dict] = []
    por_categoria: dict[str, dict] = {}
    rutas: dict[str, int] = {}
    latencias: list[float] = []

    for item in items:
        inicio = time.perf_counter()
        resultado = curador.consultar(item["question"])
        latencia_ms = round((time.perf_counter() - inicio) * 1000, 1)
        latencias.append(latencia_ms)

        es_negativa = NEGATIVA in resultado.salida.summary.lower()
        if item["category"] == "fuera_de_alcance":
            correcto = (
                es_negativa
                and not resultado.salida.evidence
                and resultado.salida.needs_human
            )
        else:
            correcto = (
                not es_negativa
                and resultado.aprobado
                and bool(resultado.salida.evidence)
                and resultado.ruta == "llm"
            )

        categoria = item["category"]
        cuenta = por_categoria.setdefault(categoria, {"correctas": 0, "total": 0})
        cuenta["total"] += 1
        if correcto:
            cuenta["correctas"] += 1
        rutas[resultado.ruta] = rutas.get(resultado.ruta, 0) + 1

        detalle.append({
            "id": item.get("id"),
            "category": categoria,
            "ruta": resultado.ruta,
            "aprobado": resultado.aprobado,
            "es_negativa": es_negativa,
            "correcto": correcto,
            "fuentes": [e.source for e in resultado.salida.evidence],
            "latencia_ms": latencia_ms,
        })

    for cuenta in por_categoria.values():
        cuenta["tasa"] = round(cuenta["correctas"] / cuenta["total"], 3) if cuenta["total"] else 0.0

    correctas = sum(d["correcto"] for d in detalle)
    return {
        "total": len(detalle),
        "correctas": correctas,
        "tasa": round(correctas / len(detalle), 3) if detalle else 0.0,
        "por_categoria": por_categoria,
        "rutas": rutas,
        "latencia_media_ms": round(sum(latencias) / len(latencias), 1) if latencias else 0.0,
        "detalle": detalle,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Evaluación del set dorado de CuradorAI")
    parser.add_argument("--modo", choices=["estructura", "completo"], default="estructura",
                        help="estructura: solo valida el set; completo: ejecuta el sistema (requiere llama-server)")
    args = parser.parse_args()

    items = cargar_golden()
    print(f"Set dorado: {len(items)} ítems")
    print(f"Categorías: {resumen_por_categoria(items)}")

    errores = validar_estructura(items)
    if errores:
        print("\nERRORES DE ESTRUCTURA:")
        for e in errores:
            print(f"  - {e}")
        sys.exit(1)
    print("Estructura válida: OK")

    neg = evaluar_negativas(items)
    print(f"\nNegativa correcta (fuera de alcance): {neg['correctas']}/{neg['total']} "
          f"({neg['tasa']*100:.0f}%)")

    if args.modo == "estructura":
        print("\nModo estructura: no se ejecuta el sistema (sin llama-server).")
        print("Para ejecución real: python scripts/evaluate.py --modo completo")
        resultado = {
            "fecha": datetime.now(timezone.utc).isoformat(),
            "modo": "estructura",
            "items": len(items),
            "categorias": resumen_por_categoria(items),
            "negativa_correcta": neg,
            "errores": errores,
        }
    else:
        # Ejecución real con el sistema (requiere RAG ingestado y llama-server)
        print("\nModo completo: ejecutando Curador + Auditor sobre el set dorado...")
        sistema = evaluar_sistema(items)
        print(f"\nCorrectas: {sistema['correctas']}/{sistema['total']} "
              f"({sistema['tasa']*100:.0f}%)")
        print(f"Por categoría: {sistema['por_categoria']}")
        print(f"Rutas: {sistema['rutas']}  |  latencia media: {sistema['latencia_media_ms']} ms")
        if sistema["rutas"].get("sin_servidor", 0) > 0:
            print("\nAVISO: llama-server no está disponible; las preguntas con "
                  "evidencia se responden con negativa. Enciende el servidor para "
                  "obtener la tasa real.")
        resultado = {
            "fecha": datetime.now(timezone.utc).isoformat(),
            "modo": "completo",
            "items": len(items),
            "categorias": resumen_por_categoria(items),
            "negativa_correcta": neg,
            "sistema": sistema,
        }

    marca = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    salida = RESULTADOS_DIR / f"results_{marca}.json"
    salida.write_text(json.dumps(resultado, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"\nResultados guardados en: {salida}")


if __name__ == "__main__":
    main()
