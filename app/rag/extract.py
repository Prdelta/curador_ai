"""Extracción de PDFs con PyMuPDF (Sección 4.2, paso 1).

Devuelve una lista de páginas con texto limpio y metadatos (documento, página,
título, año). Cada página conserva su número real para poder citar fuente y
página, como exige el plan.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

import pymupdf


@dataclass
class Pagina:
    source: str      # nombre del documento (p. ej. "ICOM-CC")
    page: int        # número de página (1-based)
    text: str        # texto limpio
    title: str | None
    year: str | None
    path: str        # ruta del archivo original


def limpiar_texto(texto: str) -> str:
    """Normaliza espacios y elimina líneas vacías repetidas."""
    texto = texto.replace("\r\n", "\n").replace("\r", "\n")
    texto = re.sub(r"[ \t]+", " ", texto)
    texto = re.sub(r"\n{3,}", "\n\n", texto)
    lineas = [linea.strip() for linea in texto.split("\n")]
    return "\n".join(lineas).strip()


def extraer_pdf(path: Path, source: str | None = None) -> list[Pagina]:
    """Extrae todas las páginas de un PDF.

    `source` es el nombre de la fuente que aparecerá en las citas. Si no se
    indica, se usa el nombre del archivo sin extensión.
    """
    path = Path(path)
    if not path.exists():
        raise FileNotFoundError(f"No existe el PDF: {path}")
    if path.suffix.lower() != ".pdf":
        raise ValueError(f"No es un PDF: {path}")

    doc = pymupdf.open(str(path))
    meta = doc.metadata or {}
    title = (meta.get("title") or "").strip() or None
    year = None
    # Intentar extraer el año de la metadata o del nombre del archivo
    for candidate in (meta.get("creationDate"), meta.get("modDate"), path.stem):
        if candidate:
            match = re.search(r"(19|20)\d{2}", str(candidate))
            if match:
                year = match.group(0)
                break

    nombre = source or path.stem
    paginas: list[Pagina] = []
    for i, page in enumerate(doc, start=1):
        texto = limpiar_texto(page.get_text("text"))
        if not texto:
            continue
        paginas.append(
            Pagina(
                source=nombre,
                page=i,
                text=texto,
                title=title,
                year=year,
                path=str(path),
            )
        )
    doc.close()
    return paginas


def extraer_directorio(directorio: Path) -> list[Pagina]:
    """Extrae todos los PDFs de un directorio (no recursivo)."""
    directorio = Path(directorio)
    if not directorio.exists():
        raise FileNotFoundError(f"No existe el directorio: {directorio}")
    paginas: list[Pagina] = []
    for pdf in sorted(directorio.glob("*.pdf")):
        paginas.extend(extraer_pdf(pdf))
    return paginas
