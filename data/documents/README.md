# Documentos reales de conservación

Coloca aquí los **15–30 PDFs reales** que alimentarán el RAG, por ejemplo:

- Guías ICOM-CC (conservación preventiva, control ambiental).
- ISO 11799 (almacenamiento de materiales de archivo y biblioteca).
- Fichas técnicas de materiales: papel, textil, madera, metal, fotografía, pergamino, cuero.
- Documentos UNESCO u otros organismos oficiales.

Después ejecuta, desde la raíz de `curador_ai`:

```powershell
.\.venv\Scripts\python.exe scripts/ingest.py
```

El pipeline extrae texto página por página, genera chunks de 600 tokens con
100 de solape, calcula embeddings con `intfloat/multilingual-e5-small` (CPU) y
guarda el store persistente en `data/vectorstore/`.

> No incluyas documentos de ejemplo ni contenido simulado: el proyecto exige
> datos y fuentes reales para que las citas sean verificables.
