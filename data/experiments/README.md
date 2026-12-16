# Resultados del experimento de deliberación

Directorio con salidas de `scripts/experimento.py`. Cada ejecución genera
`results_YYYYMMDDTHHMMSSZ.json`.

## Modos

- `cadena`: línea base actual (Analyst → Curator, sin deliberación).
- `deliberacion`: máquina de estados con ronda 2 contra-ejemplo.

## Cómo ejecutar

```powershell
# Línea base actual
.\.venv\Scripts\python.exe scripts/experimento.py --modo cadena --escenarios data/conflict_scenarios.jsonl

# Con deliberación (Opción A del diseño)
.\.venv\Scripts\python.exe scripts/experimento.py --modo deliberacion --escenarios data/conflict_scenarios.jsonl
```

## Métricas (modo mock, sin Ollama)

| Métrica | Significado |
|---------|-------------|
| `recall_conflicto` | Conflictos detectados ÷ escenarios con conflicto inicial |
| `escalamientos_falsos` | Escalamientos donde el escenario esperaba `decision_*` |
| `invocaciones_llm` | Llamadas al cliente LLM (doble en modo mock) |
| `latencia_no_llm_ms_p50/p95` | Latencia de orquestación + auditor, excluyendo LLM |

## Limitación del modo mock

El cliente LLM es un doble (`_CuradorFalsoEscenario`) que devuelve respuestas
pre-declaradas desde `curator_rondas`. Esto mide **coordinación entre agentes**,
no correctitud documental real. La correctitud de citas sobre el golden set
solo se puede medir con `--cliente real` (requiere el servicio Ollama local en
`127.0.0.1:11434` y el modelo configurado en `.env`).

Los escenarios están en `data/conflict_scenarios.jsonl` (12 ítems: 4
convergentes ronda 1, 4 resueltos ronda 2, 4 escalamiento persistente).
