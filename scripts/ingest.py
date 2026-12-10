"""Ingesta RAG (Semana 1 del plan).

Pipeline:
    PDFs -> extracción (PyMuPDF) -> chunks (600 tokens, 100 solape)
         -> embeddings (multilingual-e5-small, CPU) -> vector store persistente

Uso:
    python scripts/ingest.py
    python scripts/ingest.py --reindexar
    python scripts/ingest.py --documentos ./data/documents --chunk 600 --overlap 100

Si no hay PDFs en `data/documents`, lo indica y no genera un store vacío.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

from app.config import settings  # noqa: E402
from app.rag.extract import extraer_directorio  # noqa: E402
from app.rag.chunking import chunk_paginas  # noqa: E402
from app.rag.embeddings import Embedder  # noqa: E402
from app.rag.store import VectorStore  # noqa: E402


def main() -> None:
    parser = argparse.ArgumentParser(description="Ingesta RAG de CuradorAI")
    parser.add_argument("--documentos", default=str(settings.documents_dir))
    parser.add_argument("--vectorstore", default=str(settings.vectorstore_dir))
    parser.add_argument("--chunk", type=int, default=settings.chunk_size_tokens)
    parser.add_argument("--overlap", type=int, default=settings.chunk_overlap_tokens)
    parser.add_argument("--reindexar", action="store_true",
                        help="Vacía el vector store antes de ingerir")
    args = parser.parse_args()

    documentos = Path(args.documentos)
    vectorstore = Path(args.vectorstore)

    print("=" * 60)
    print(" INGESTA RAG — CuradorAI")
    print("=" * 60)
    print(f"Documentos: {documentos}")
    print(f"Vector store: {vectorstore}")

    if not documentos.exists():
        print(f"\nERROR: no existe el directorio de documentos: {documentos}")
        sys.exit(1)

    pdfs = sorted(documentos.glob("*.pdf"))
    if not pdfs:
        print(f"\nNo hay PDFs en {documentos}.")
        print("Coloca 15–30 documentos reales de conservación y vuelve a ejecutar.")
        sys.exit(1)
    print(f"PDFs encontrados: {len(pdfs)}")

    # 1. Extracción
    print("\n[1/4] Extrayendo texto...")
    paginas = extraer_directorio(documentos)
    print(f"  páginas con texto: {len(paginas)}")
    if not paginas:
        print("ERROR: ningún PDF contiene texto extraíble.")
        sys.exit(1)

    # 2. Chunking
    print("[2/4] Generando chunks...")
    chunks = chunk_paginas(paginas, args.chunk, args.overlap)
    print(f"  chunks: {len(chunks)}")

    # 3. Embeddings
    print("[3/4] Calculando embeddings (CPU)...")
    embedder = Embedder(settings.embedding_model, prefer_gpu=False)
    print(f"  backend: {embedder.backend}  |  dimensión: {embedder.dim}")
    embeddings = embedder.embed_documents([c.text for c in chunks])

    # 4. Vector store
    print("[4/4] Guardando vector store...")
    store = VectorStore(vectorstore)
    if args.reindexar:
        store.vaciar()
        print("  store vaciado (--reindexar)")
    store.agregar(chunks, embeddings)
    store.guardar()

    print("\nIngesta terminada.")
    print(f"  chunks totales en el store: {store.tamano()}")
    print(f"  embeddings: {store.embeddings_path}")
    print(f"  metadata:   {store.chunks_path}")


if __name__ == "__main__":
    main()
