# Diseño: ciclo automático de agentes con simulación de riesgo para demostración

Fecha: 2026-12-16

## Intención

Preparar el proyecto para una demostración de curso: los siete agentes deben
trabajar **solos, en ciclos frecuentes e interactuando entre sí**, con un mismo
`trace_id`, y el presentador debe poder provocar una ventana de riesgo de
15 segundos con un botón en el panel. El foco de la demo es **ver la
interacción de los agentes**, no ver un número de riesgo en pantalla.

Hoy el único productor periódico es `app/simulation.py` (muestras benignas cada
2 s), el panel corre `/estado` y hay scripts manuales para el resto. No existe
scheduler ni configuración de intervalos, y la capa de deliberación está rota.

## Objetivos

1. Ciclo automático en proceso que encadene Sensor → Analyst → Curator+Auditor →
   deliberación → Planner → Executor → Reporter, con `trace_id` compartido.
2. Simulador que produzca riesgo **real** (mediciones fuera del perfil), no un
   flag forzado, durante 15 s al pulsar un botón.
3. Reparar la capa de deliberación para que el encadenamiento funcione y los
   tests existentes dejen de fallar.
4. Mantener el human-in-the-loop: ninguna aprobación se auto-resuelve.

## No objetivos

- Mostrar un widget o valor de riesgo nuevo en el panel (pedido explícito).
- Auto-aprobar acciones o conectar un actuador real (`control_actuator` sigue
  siendo stub).
- Reentrenar el modelo ni modificar `Predictor` / `app/ml/predictor.py`.
- Agregar dependencias (APScheduler, Celery, cron externo).
- Simular valores físicamente realistas: la inyección es sintética y extrema
  a propósito, para que la agregación por minuto del predictor supere el umbral.

## Anti-objetivos

- Que `GET /api/curador/estado` dispare LLM o deliberación: el test
  `tests/test_deliberacion_api.py::test_estado_no_dispara_deliberacion` lo
  prohíbe y el camino rápido debe seguir siendo determinista.
- Escribir un archivo de informe en cada ciclo (spam en `data/reports/`).
- Tocar la tabla `measurements` del proyecto base.

## Restricciones

- `OllamaClient` tiene timeout de 180 s (`app/llm/client.py`); en el ciclo se
  usa un cliente con timeout corto y un presupuesto máximo de llamadas.
- El simulador es un `subprocess.Popen` separado (`app/simulation.py`): la API
  no puede llamarlo directamente; se coordina por un archivo de control y el
  botón se asegura de que el proceso esté activo.
- `Predictor` calcula riesgo sobre la predicción a 30 min construida con
  promedios por minuto. Con el régimen elegido (40 °C cada 2 s durante 15 s)
  entran ~8 muestras altas en el minuto y el promedio queda alrededor de
  26 °C, por encima del límite de 24 °C del perfil de papel. Se mantiene el
  intervalo de 2 s del simulador; no se altera su cadencia.
- Firmas ya exigidas por los tests (no negociables):
  - `registrar_deliberacion(trace_id, ronda, agente, posicion, veredicto, path=None)`
  - `leer_deliberaciones(trace_id=None, path=None) -> list[dict]`
  - `leer_ultima_deliberacion(path=None) -> dict | None` con claves
    `trace_id`, `rondas` (cada una con `agente`, `posicion`, `veredicto`) y
    `veredicto`.
  - Tabla `deliberaciones` creada por `inicializar_tablas`, sin FK a
    `measurements`.
- `app/orchestrator/machine.py` importa `leer_deliberaciones` y
  `registrar_deliberacion` de `app.db`; hoy no existen, por eso falla la importación.

## Approaches considerados

**A. Scheduler dentro de la API (elegido).** `app/orchestrator/ciclo.py` corre
en un hilo arrancado en el `startup` de `app/main.py`, con intervalo
configurable (~10 s) y un `Lock` que evita solapes. Reaprovecha el panel, que
ya muestra eventos y `agent_runs`. Contras: toca más archivos y hay que reparar
la deliberación.

**B. Script de terminal con `while True`.** Más rápido de armar, pero no
conecta con la API ni con la timeline del dashboard y duplica la orquestación.
Descartado: la demo quiere ver el sistema trabajando, no un log suelto.

**C. `setInterval` desde el panel hacia un endpoint.** Muy visual, pero solo
corre con el navegador abierto y se solapa con varias pestañas. Descartado.

Se eligió **A** porque es la única que muestra el sistema completo actuando
sin intervención y aprovecha la observabilidad existente.

## Cómo se construye (decidido)

### 1. Configuración (`app/config.py` / `.env.example`)

- `ciclo_intervalo_segundos: int = 10`
- `ciclo_habilitado: bool = True`
- `demo_riesgo_segundos: int = 15`
- `demo_riesgo_temperatura_c: float = 40.0`
- `ciclo_llm_timeout_segundos: float = 20.0`
- `ciclo_llm_max_llamadas: int = 2`

### 2. Orquestador (`app/orchestrator/ciclo.py`, nuevo)

- `run_ciclo(material="papel", ventana_minutos=60) -> dict`: genera `trace_id`,
  ejecuta `SensorAgent` y `AnalystAgent`, registra `agent_runs`/`events` para
  ambos y persiste el contexto del ciclo en `ciclos`.
- Al inicio, `reanudar_aprobaciones()` revisa los ciclos con estado
  `pendiente`: reconstruye el `Plan` con el **mismo `trace_id`**, `riesgo`,
  `motivo` y `salida` guardados y vuelve a llamar a `ExecutorAgent`. Nunca llama
  a `resolver_aprobacion`: si la aprobación sigue pendiente, la tarea sigue en
  `pendiente_aprobacion`; si el humano la resolvió, se ejecuta con esa clave.
- Si `riesgo in ("medio", "alto")`, continúa:
  - Chequeo rápido de Ollama (`OllamaClient.verificar()`). Si falla o el vector
    store está vacío, se usa `_fallback_curador(...)`: un `CuradorOutput`
    determinista con `evidence=[]`, `confidence=0.0`, `needs_human=True` y una
    recomendación `requires_human=True`. Así aparece una tarea
    `control_actuator` y se puede demostrar el HITL aun sin LLM.
  - Si hay LLM, `CuratorAgent.consultar(...)` con presupuesto de
    `ciclo_llm_max_llamadas` y cliente con `ciclo_llm_timeout_segundos`.
  - Si `riesgo == "alto"` y el presupuesto lo permite:
    `OrquestadorDeliberacion.evaluar(...)`; sus rondas quedan en
    `deliberaciones` vía `registrar_deliberacion`.
  - `PlannerAgent.planificar(riesgo, motivo, salida, trace_id)` →
    `ExecutorAgent.ejecutar(plan)`; se registran sus `agent_runs`.
  - `reporter`: se registra un `agent_runs` liviano con un resumen del ciclo
    (eventos del `trace_id`); `scripts/informe_diario.py` sigue generando el
    archivo real. Así aparecen los siete agentes sin llenar `data/reports/`.
- `start_scheduler()` / `stop_scheduler()` / `solicitar_ciclo()` / `estado_ciclo()`:
  hilo `daemon` con `threading.Lock`, bucle de 1 s que dispara por intervalo o
  por solicitud del botón. Un solo ciclo a la vez.

### 3. Simulación con ventana de riesgo (`app/simulation.py`)

- Archivo de control: `data/logs/demo_riesgo.json` con `{"until": <iso UTC>}`.
- El worker lo lee en cada tick. Mientras `now < until` inserta
  `temperature_c = demo_riesgo_temperatura_c` (40 °C) cada 2 s, con
  `source = 'serial:simulado'`; fuera de la ventana vuelve a la senoide.
- Con 40 °C cada 2 s durante 15 s, el promedio del minuto ronda los 26 °C y
  `Predictor` devuelve riesgo alto sin tocar Analista ni usar flags.

### 4. Endpoints (`app/main.py`)

- `POST /api/curador/demo/riesgo` con `{segundos: int = 15}`: si el simulador
  no está activo, lo arranca con `start_simulator()`; luego escribe la ventana
  y llama a `solicitar_ciclo()`. No devuelve el valor de riesgo.
- `GET /api/curador/demo/riesgo`: estado de la ventana activa.
- `GET /api/curador/deliberacion?trace_id=...`: usa
  `leer_ultima_deliberacion` / `leer_deliberaciones`.
- `GET /api/curador/estado`: incluye `"deliberacion"`, sin instanciar el
  orquestador.
- `GET /api/curador/ciclo`: estado del scheduler para la demo.
- `startup` llama a `start_scheduler()` si `ciclo_habilitado`; `shutdown`
  detiene simulador y scheduler.

### 5. Reparación de persistencia (`app/db.py`)

- Añadir tabla `deliberaciones` y las tres funciones con las firmas anteriores.
- Añadir tabla `ciclos(trace_id, material, riesgo, motivo, salida_json, estado,
  created_at_utc)` y `registrar_ciclo`, `leer_ciclos_pendientes`, `marcar_ciclo`.

### 6. Panel (`dashboard/app.py`, `app/services/api_client.py`, plantillas)

- Nuevo botón **«Inyectar riesgo (15 s)»** en la tarjeta de simulación:
  `POST /demo-riesgo` → `api_client.demo_riesgo(15)` → `flash` de confirmación.
- Sin widget nuevo de riesgo: la interacción se observa en la timeline de
  eventos y en las ejecuciones de agentes que ya muestra el panel.

### 7. Pruebas

- `tests/test_ciclo.py`: `run_ciclo` con agentes monkeypatched: riesgo bajo sin
  LLM, riesgo alto encadena los siete, fallback sin LLM genera aprobación,
  reanudación no auto-aprueba.
- `tests/test_simulacion_demo.py`: archivo de control, valor inyectado y
  superación del umbral del perfil.
- `tests/test_scheduler.py`: no solape y bandera de solicitud.
- `tests/test_demo_button.py`: el botón arranca el simulador si hace falta e
  inyecta 15 s.
- Los tests existentes de deliberación DB/API deben pasar sin cambios.

## Decisiones de diseño

1. **Magnitud y cadencia (decisión del usuario):** se usan 40 °C manteniendo
   los 2 s del simulador, en vez de 28 °C o de una cadencia más rápida. El
   promedio del minuto queda ~26 °C, sobre el umbral de 24 °C. Es dato
   sintético de demo, no una medición realista.
2. **Salida para el Planner:** fallback `CuradorOutput` determinista cuando no
   hay evidencia/LLM, con recomendación `requires_human=True`, para que el HITL
   se vea siempre.
3. **Reanudación:** estado del ciclo persistido en tabla `ciclos`; se re-ejecuta
   el `Executor` con el `trace_id` original. Nunca se auto-resuelve una aprobación.
4. **Botón:** arranca el simulador si está detenido, para que la demo funcione
   aunque el presentador olvide activarlo antes.
5. **Presupuesto LLM:** health-check previo, timeout de 20 s y máximo 2
   llamadas por ciclo. Si Ollama está colgado, se usa el fallback y el ciclo
   sigue; se acepta que un ciclo en curso mantiene el lock.
