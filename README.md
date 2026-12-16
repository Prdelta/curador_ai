# CuradorAI — SMA de conservación preventiva con IA local

Sistema multiagente preparado para leer telemetría ESP32, detectar y predecir riesgos
de conservación, explica el riesgo con citas de documentos reales (RAG), recomienda
acciones priorizadas, audita sus propias afirmaciones y genera informes y alertas.

El procesamiento y el modelo se ejecutan localmente. La base actual contiene
datos históricos simulados de Puno; no representa lecturas en vivo del ESP32.

## Contexto

Reutiliza el proyecto base `conservacion_esp32` (ESP32 + DHT22 + luz + PIR →
colector → SQLite WAL → API local → panel Flask de CuradorAI).

| Campo | Valor |
|---|---|
| Curso | Tecnologías Emergentes |
| Hardware | ROG Strix · i7 13.ª gen · RTX 4050 (6 GB) · 32 GB RAM |
| Modelo local | `qwen3.5:4b` con Ollama, definido en `.env` |
| LLM | API nativa de Ollama en `http://127.0.0.1:11434` |
| Embeddings | `intfloat/multilingual-e5-small` (CPU) |
| Vector store | Numpy persistente (`embeddings.npy` + `chunks.json`) — Chroma bloqueado por gRPC en Windows |
| API | FastAPI |
| Orquestación | Máquina de estados propia |

## Estructura

```
curador_ai/
├── app/
│   ├── main.py              # Punto de entrada FastAPI
│   ├── config.py            # Configuración centralizada
│   ├── api/                 # chat, informes, agentes, aprobaciones
│   ├── agents/              # sensor, analyst, curator, planner, executor, auditor, reporter
│   ├── rag/                 # ingest, embeddings, retriever, citations
│   ├── llm/                 # cliente Ollama, prompts, schemas (Pydantic)
│   ├── tools/               # sensor, reportes, notificación, registro
│   ├── orchestrator/        # grafo y estado
│   └── observability/       # logs y métricas
├── data/
│   ├── documents/           # PDFs reales de conservación (15-30)
│   ├── profiles/            # perfiles de material (JSON)
│   ├── vectorstore/         # store numpy persistente (embeddings.npy + chunks.json)
│   └── golden_set/          # 50 preguntas + respuestas expertas
├── scripts/                 # ingesta, ciclo, informe, evaluación
├── tests/                   # pytest + Pydantic
├── dashboard/               # panel Flask, plantillas y estilos locales
├── .env.example
├── requirements.txt
└── README.md
```

## Requisitos

- Python 3.11+ (64 bits)
- Ollama instalado y el modelo `qwen3.5:4b` descargado localmente
- ESP32 enviando telemetría por USB (proyecto base `conservacion_esp32`)

## Estado de implementación

| Componente | Estado |
|---|---|
| Estructura del repo, config, dependencias | ✅ Hecho |
| `app/db.py` + tablas `events`, `agent_runs`, `reports`, `approvals` | ✅ Hecho |
| `SensorAgent` (determinista, lee SQLite, huecos) | ✅ Hecho |
| `AnalystAgent` (ML, `modeling.forecast` + riesgo por material) | ✅ Hecho |
| `AuditorAgent` v1 (reglas: valida citas y coherencia) | ✅ Hecho |
| 7 perfiles de material | ✅ Hecho |
| Set dorado de 50 ítems (20/15/10/5) | ✅ Hecho |
| `scripts/ciclo.py`, `scripts/evaluate.py`, `scripts/inicializar_db.py` | ✅ Hecho |
| Pipeline RAG (extracción, chunking, embeddings, store, retriever, citas) | ✅ Hecho (validado con PDF de prueba y e5 real) |
| `scripts/ingest.py`, `scripts/ciclo.py`, `scripts/evaluate.py`, `scripts/inicializar_db.py` | ✅ Hecho |
| Tests (51) | ✅ Pasando |
| `CuratorAgent` (RAG, negativa determinista, auditoría con reintento) | ✅ Hecho |
| Cliente Ollama con API local nativa | ✅ Hecho |
| `scripts/consultar.py` y `evaluate --modo completo` | ✅ Hecho |
| `PlannerAgent` + `ExecutorAgent` con allowlist y aprobación humana | ✅ Hecho |
| `scripts/plan_accion.py`, `scripts/aprobar.py`, `scripts/informe_diario.py` | ✅ Hecho |
| Endpoints `/api/curador/*` conectados a agentes/base | ✅ Hecho (API no iniciada) |
| Ingesta documental | ✅ 5 PDFs presentes en `data/documents/` y vector store generado |
| Planner / Executor / aprobaciones / Telegram (tool) | ✅ Hecho |
| Dashboard Flask | ✅ Flujo de agentes, IA local, RAG, aprobaciones y eventos |

> La base SQLite está incluida. Como sus mediciones llegan hasta el 9 de diciembre
> de 2026, el sensor aparece como caducado hasta conectar telemetría reciente.

## Instalación

```powershell
# 1. Entorno virtual
py -3 -m venv .venv
.\.venv\Scripts\activate

# 2. Dependencias
pip install -r requirements.txt

# 3. Variables de entorno
copy .env.example .env
# Instala Ollama y descarga el modelo configurado
ollama pull qwen3.5:4b

# 4. Desde la raíz del proyecto, iniciar todo
..\start_dashboard.bat
```

Para levantar solo la API desde `curador_ai`, usa `python -m app.main`.

## Dashboard Flask para la presentación

El panel recomendado es la aplicación Flask local, con resumen ambiental,
flujo de agentes, supervisión de Ollama, consultas RAG, aprobaciones
humanas y trazabilidad. Su interfaz usa CSS local y funciona sin CDNs.

Al iniciar el panel desde `start_dashboard.bat`, se comprueba el modelo exacto
de `.env` y luego se inician API FastAPI y Flask. Si Ollama está instalado pero
no activo, el lanzador intenta iniciar `ollama serve`. Si falta Ollama o el tag
configurado, el arranque se detiene con instrucciones claras. Los logs se
guardan en `data/logs/`.

Los servicios que ya estén activos se reutilizan. Al cerrar el panel o pulsar
Ctrl+C en la ventana del lanzador, se detienen los procesos iniciados por ese
lanzador. Los procesos que ya estaban activos quedan intactos.

```powershell
# Desde la raíz del proyecto
.\start_dashboard.bat
```

El panel abre `http://127.0.0.1:8501`; la API queda disponible en
`http://127.0.0.1:8700`. Ollama usa `OLLAMA_BASE_URL` (por defecto
`http://127.0.0.1:11434`).
El indicador de IA se actualiza cada diez segundos.


## Configuración de Ollama

`OLLAMA_BASE_URL`, `OLLAMA_MODEL`, `OLLAMA_TEMPERATURE` y `OLLAMA_NUM_CTX` se
definen en `.env`. El lanzador y la aplicación leen los mismos valores. El tag
por defecto es `qwen3.5:4b`; descárgalo una vez con `ollama pull qwen3.5:4b`.
La comprobación del panel exige coincidencia exacta del tag configurado.

## Comandos

```powershell
# Ingesta RAG: coloca los PDFs en data/documents/ y ejecuta
.\.venv\Scripts\python.exe scripts/ingest.py
.\.venv\Scripts\python.exe scripts/ingest.py --reindexar   # reconstruir el store

# Inicializar tablas nuevas (requiere que exista la base del proyecto base)
.\.venv\Scripts\python.exe scripts/inicializar_db.py

# Ciclo de monitoreo determinista (Sensor -> Analista -> alerta)
.\.venv\Scripts\python.exe scripts/ciclo.py
.\.venv\Scripts\python.exe scripts/ciclo.py --material papel --ventana 60 --json

# Consulta con RAG + citas (si la base del colector aún no existe, avisa)
.\.venv\Scripts\python.exe scripts/consultar.py "¿Qué humedad necesita el papel?"
.\.venv\Scripts\python.exe scripts/consultar.py "¿Qué riesgo hay?" --material papel --con-datos --json

# Evaluación del set dorado
.\.venv\Scripts\python.exe scripts/evaluate.py --modo estructura
.\.venv\Scripts\python.exe scripts/evaluate.py --modo completo   # requiere store + Ollama + modelo configurado

# Plan de acción con aprobación humana (HITL)
.\.venv\Scripts\python.exe scripts/plan_accion.py --material papel
.\.venv\Scripts\python.exe scripts/aprobar.py --listar
.\.venv\Scripts\python.exe scripts/aprobar.py --id 1 --decision aprobado --por "Tu nombre"
# reanudar con el mismo --trace-id que mostró plan_accion.py

# Informe diario
.\.venv\Scripts\python.exe scripts/informe_diario.py

# Tests
.\.venv\Scripts\python.exe -m pytest tests/
```

### Seguridad de las acciones

- Sólo las herramientas de la allowlist (Sección 5.2) pueden ejecutarse.
- `control_actuator` requiere una aprobación humana registrada en `approvals`;
  sin ella la tarea queda `pendiente_aprobacion`.
- No hay controlador de hardware conectado: la acción aprobada se registra
  pero `ejecutado=False` (stub seguro). No se simula una acción física real.
- `send_telegram` sólo hace una llamada de red si configuras
  `TELEGRAM_BOT_TOKEN` y `TELEGRAM_CHAT_ID` en `.env`; si no, no hace nada.

### Pruebas aisladas (datos sintéticos)

Para verificar el flujo completo sin datos reales, los scripts aceptan rutas
alternativas, de modo que nada se escribe en `data/documents/` ni en la base
del proyecto base:

```powershell
.\.venv\Scripts\python.exe scripts/inicializar_db.py --db ".\ruta\mediciones.sqlite3"
.\.venv\Scripts\python.exe scripts/ciclo.py --db ".\ruta\mediciones.sqlite3" --config ".\ruta\config.json"
.\.venv\Scripts\python.exe scripts/ingest.py --documentos ".\ruta\docs" --vectorstore ".\ruta\store" --reindexar
```

> Los datos sintéticos se usan **solo para pruebas**. La demo y el informe
> deben usar exclusivamente documentos y mediciones reales (decisión D7).

Resultado de la verificación sintética: 6 páginas → 6 chunks con embeddings e5;
`SensorAgent=ok` (T=26.8 °C, HR=71.5 %), `AnalystAgent=riesgo alto`, eventos
registrados; respuestas con cita correcta y negativa correcta para preguntas
fuera de alcance.

## Agentes

| Agente | Tipo | Responsabilidad |
|---|---|---|
| SensorAgent | Determinista | Lee ventana de SQLite, resumen validado + huecos |
| AnalystAgent | ML | Predicción 30 min + nivel de riesgo (modeling.forecast) |
| CuratorAgent | LLM + RAG | Explicación + recomendaciones + citas obligatorias |
| PlannerAgent | Herramientas | Tareas con prioridad y plazo |
| ExecutorAgent | Herramientas | Acciones ejecutadas + log |
| AuditorAgent | LLM + reglas | Verifica citas, aprueba/rechaza afirmaciones |
| ReporterAgent | LLM | Informe diario Markdown/PDF |

## Evaluación

Set dorado de 50 ítems en `data/golden_set/golden.jsonl`, ejecutado con
`scripts/evaluate.py`. Métricas: exactitud, precisión de citas, fidelidad,
relevancia, negativa correcta, latencia p50/p95, tasa de alucinación.

## Proyecto base

`D:\UNAP kevin\semestres\X\tecnologias eregentes\proyecto\conservacion_esp32`

## Plan

5 semanas (ver `CuradorAI_PLAN.md` en la carpeta padre). Semanas 1-5 definidas
en el documento de plan. MVP mínimo: Sensor, Curador y Auditor; RAG con citas;
chat y alerta de Telegram.
