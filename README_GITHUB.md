# CuradorAI — SMA de conservación preventiva con IA local

Sistema multiagente que lee datos reales del ESP32, detecta y predice riesgos de conservación, explica el riesgo con citas de documentos reales (RAG), recomienda acciones priorizadas, audita sus propias afirmaciones y genera informes y alertas.

## Estructura
- `app/` - Aplicación FastAPI con agentes, RAG, LLM y herramientas
- `data/` - Documentos, perfiles de material, vector store y golden set
- `scripts/` - Scripts de ingesta, ciclo, informe y evaluación
- `tests/` - Pruebas pytest con Pydantic
- `web/` - Sección "Asistente" del panel

## Para subir a GitHub

```bash
# Crear repositorio en GitHub primero (en la web)
# Luego:

cd curador_ai
git remote add origin git@github.com:tu-usuario/curador_ai.git
# o: git remote add origin https://github.com/tu-usuario/curador_ai.git
git branch -M main
git push -u origin main
```

## .gitignore
Archivos excluidos: venv, .env, datos SQLite, vector store, reports, logs, pytest cache, archivos IDE, etc.