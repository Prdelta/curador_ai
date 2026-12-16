# Ciclo Automático de Agentes con Demo de Riesgo Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Ejecutar automáticamente a los siete agentes en ciclos frecuentes con un `trace_id` compartido y permitir que un botón del panel inyecte 15 s de datos de riesgo reales para la demostración.

**Architecture:** Un scheduler en segundo plano (`threading`, sin dependencias nuevas) arranca con la API, dispara `run_ciclo()` cada 10 s y encadena los agentes solo cuando hay riesgo; el simulador (proceso aparte) lee un archivo de control para emitir mediciones fuera de perfil durante 15 s. La capa de deliberación y la persistencia de ciclos se reparan primero porque el ciclo las necesita.

**Tech Stack:** Python 3.x, FastAPI, Flask + HTMX, SQLite, `threading`, pytest. Sin dependencias nuevas.

**Spec:** `docs/superpowers/specs/2026-12-16-ciclo-agentes-demo-design.md`

## Global Constraints

- Valores fijos del diseño: `ciclo_intervalo_segundos=10`, `ciclo_habilitado=True`, `demo_riesgo_segundos=15`, `demo_riesgo_temperatura_c=40.0`, `ciclo_llm_timeout_segundos=20.0`, `ciclo_llm_max_llamadas=2`.
- El worker de simulación inserta cada 2 s dentro y fuera de la ventana; marca muestras con `source='serial:simulado'`.
- `Predictor` promedia por minuto: 40 °C cada 2 s durante 15 s dejan ~8 muestras altas y un promedio de ~26 °C, sobre el umbral de 24 °C (decisión del usuario).
- Presupuesto LLM: health-check previo, timeout 20 s y máximo 2 llamadas por ciclo; sin LLM se usa fallback determinista.
- No modificar la tabla `measurements`; `deliberaciones` y `ciclos` no tienen FK hacia ella.
- Firmas obligatorias: `registrar_deliberacion(trace_id, ronda, agente, posicion, veredicto, path=None)`, `leer_deliberaciones(trace_id=None, path=None)`, `leer_ultima_deliberacion(path=None)`.
- `GET /api/curador/estado` NO debe instanciar `OrquestadorDeliberacion` ni llamar al LLM.
- Las aprobaciones humanas nunca se auto-resuelven; `control_actuator` sigue siendo stub.
- Sin dependencias nuevas (no APScheduler, Celery ni cron externo).
- Entorno Windows/PowerShell: ejecutar los comandos tal cual; no usar `&&`.

## Review Focus

1. **Base SQLite ausente:** `/estado` y `/deliberacion` responden 200 con `deliberacion: null`, nunca 500 → tests de Task 2.
2. **Riesgo bajo:** el ciclo termina en Sensor+Analyst, sin Curator ni LLM → `test_ciclo_bajo_no_llama` en Task 5.
3. **Sin LLM / vector store vacío:** se genera un `CuradorOutput` de fallback con recomendación `requires_human=True` para que el HITL aparezca → `test_ciclo_fallback_genera_aprobacion` en Task 5.
4. **Ciclos solapados:** solo una ejecución concurrente → `test_scheduler_no_solapa` en Task 6.
5. **Reanudación:** reconstruir el plan con el `trace_id` original nunca auto-aprueba → `test_reanudacion_no_autoaprueba` en Task 5.

---

### Task 1: Persistencia de deliberaciones y ciclos

**Files:**
- Modify: `app/db.py` (DDL en `TABLAS_NUEVAS`, funciones al final)
- Test: `tests/test_deliberacion_db.py` (ya existe), `tests/test_ciclos_db.py` (nuevo)

**Interfaces:**
- Consumes: `connect()`, `inicializar_tablas()`, `utc_now()` de `app/db.py`.
- Produces:
  - `registrar_deliberacion(trace_id: str, ronda: int, agente: str, posicion: dict | None, veredicto: str | None, path: Path | None = None) -> None`
  - `leer_deliberaciones(trace_id: str | None = None, path: Path | None = None) -> list[dict]`
  - `leer_ultima_deliberacion(path: Path | None = None) -> dict | None` con `trace_id`, `rondas` (`agente`, `posicion`, `veredicto`) y `veredicto`.
  - `registrar_ciclo(trace_id: str, material: str, riesgo: str, motivo: str, salida_json: str, estado: str = "pendiente", path: Path | None = None) -> None`
  - `leer_ciclos_pendientes(path: Path | None = None) -> list[dict]`
  - `marcar_ciclo(trace_id: str, estado: str, path: Path | None = None) -> None`

- [ ] **Step 1: Verificar falla actual**

Run: `pytest tests/test_deliberacion_db.py -v`
Expected: FAIL con `ImportError: cannot import name 'leer_deliberaciones' from 'app.db'`.

- [ ] **Step 2: Agregar tablas al DDL**

En `TABLAS_NUEVAS`: `deliberaciones(id, trace_id, ronda, agente, posicion, veredicto, timestamp_utc)` con índice por `trace_id`; `ciclos(trace_id PRIMARY KEY, material, riesgo, motivo, salida_json, estado, created_at_utc)`. Sin FK a `measurements`.

- [ ] **Step 3: Implementar las seis funciones**

`posicion` y `salida_json` se guardan con `json.dumps(..., ensure_ascii=False)` (aceptar `str` ya serializado en `salida_json`). `leer_ultima_deliberacion` agrupa rondas por el `trace_id` más reciente ordenadas por `ronda`/`id` y devuelve `None` si el archivo no existe. `leer_ciclos_pendientes` filtra `estado='pendiente'`.

- [ ] **Step 4: Escribir el test de ciclos**

```python
def test_ciclo_roundtrip(tmp_path):
    db = tmp_path / "mediciones.sqlite3"; db.touch()
    inicializar_tablas(path=db)
    registrar_ciclo("t1", "papel", "alto", "HR alta", '{"summary": "x"}', path=db)
    pendientes = leer_ciclos_pendientes(path=db)
    assert pendientes[0]["trace_id"] == "t1"
    marcar_ciclo("t1", "reanudado", path=db)
    assert leer_ciclos_pendientes(path=db) == []
```

- [ ] **Step 5: Verificar**

Run: `pytest tests/test_deliberacion_db.py tests/test_ciclos_db.py -v`
Expected: PASS (5 + 1 tests).

- [ ] **Step 6: Commit**

```bash
git add app/db.py tests/test_ciclos_db.py
git commit -m "fix: restaurar persistencia de deliberaciones y ciclos"
```

---

### Task 2: Endpoints de deliberación y estado

**Files:**
- Modify: `app/main.py:21-32,130-136,215-227`
- Test: `tests/test_deliberacion_api.py` (ya existe)

**Interfaces:**
- Consumes: `leer_ultima_deliberacion`, `leer_deliberaciones` de Task 1.
- Produces: `GET /api/curador/deliberacion?trace_id=...` → dict agrupado o `null`; `/estado` incluye `"deliberacion"`.

- [ ] **Step 1: Verificar falla actual**

Run: `pytest tests/test_deliberacion_api.py -v`
Expected: FAIL en `test_estado_no_dispara_deliberacion` y en el endpoint inexistente.

- [ ] **Step 2: Implementar**

Importar las funciones de `app.db`; añadir `"deliberacion": leer_ultima_deliberacion()` a `/estado` sin importar ni instanciar `OrquestadorDeliberacion`; crear `GET /api/curador/deliberacion` con `trace_id` opcional que devuelve `None` si no hay base.

- [ ] **Step 3: Verificar**

Run: `pytest tests/test_deliberacion_api.py -v`
Expected: PASS (4 tests).

- [ ] **Step 4: Commit**

```bash
git add app/main.py
git commit -m "fix: exponer deliberaciones en la API sin disparar LLM"
```

---

### Task 3: Configuración del ciclo y de la demo

**Files:**
- Modify: `app/config.py:46-53`
- Modify: `.env.example:25-28`
- Test: `tests/test_config_ciclo.py` (nuevo)

**Interfaces:**
- Produces: `settings.ciclo_intervalo_segundos`, `ciclo_habilitado`, `demo_riesgo_segundos`, `demo_riesgo_temperatura_c`, `demo_riesgo_intervalo_segundos`, `ciclo_llm_timeout_segundos`, `ciclo_llm_max_llamadas`.

- [ ] **Step 1: Escribir el test**

```python
def test_valores_por_defecto_del_ciclo():
    from app.config import Settings

    s = Settings(_env_file=None)
    assert s.ciclo_intervalo_segundos == 10
    assert s.ciclo_habilitado is True
    assert s.demo_riesgo_segundos == 15
    assert s.demo_riesgo_temperatura_c == 40.0
    assert s.ciclo_llm_timeout_segundos == 20.0
    assert s.ciclo_llm_max_llamadas == 2
```

- [ ] **Step 2: Verificar que falla**

Run: `pytest tests/test_config_ciclo.py -v`
Expected: FAIL por campo desconocido.

- [ ] **Step 3: Agregar los seis campos con `Field(...)` y sus equivalentes en `.env.example`**

- [ ] **Step 4: Verificar**

Run: `pytest tests/test_config_ciclo.py -v`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add app/config.py .env.example tests/test_config_ciclo.py
git commit -m "feat: configurar intervalo, inyección y presupuesto LLM del ciclo"
```

---

### Task 4: Simulación con ventana de riesgo

**Files:**
- Modify: `app/simulation.py:14-31,71-98`
- Test: `tests/test_simulacion_demo.py` (nuevo)

**Interfaces:**
- Consumes: campos de Task 3.
- Produces:
  - `DEMO_RIESGO_PATH: Path`
  - `activar_riesgo(segundos: int | None = None, ahora: datetime | None = None) -> dict`
  - `estado_riesgo(ahora: datetime | None = None) -> dict`
  - `muestra_demo(elapsed: float, ahora: datetime | None = None) -> tuple[float, float, int, int] | None`
  - `ventana_activa(ahora: datetime | None = None) -> bool`

- [ ] **Step 1: Escribir los tests**

```python
from datetime import datetime, timedelta, timezone
from app import simulation

def test_ventana_de_riesgo_expira(tmp_path, monkeypatch):
    monkeypatch.setattr(simulation, "DEMO_RIESGO_PATH", tmp_path / "demo_riesgo.json")
    ahora = datetime(2026, 12, 16, 12, 0, tzinfo=timezone.utc)

    activo = simulation.activar_riesgo(15, ahora=ahora)
    assert activo["activo"] is True
    assert simulation.muestra_demo(0, ahora=ahora) == (40.0, 49, 0, 0)
    assert simulation.estado_riesgo(ahora=ahora)["activo"] is True

    despues = ahora + timedelta(seconds=16)
    assert simulation.muestra_demo(16, ahora=despues) is None
    assert simulation.estado_riesgo(ahora=despues)["activo"] is False

def test_inyeccion_supera_perfil_papel():
    from app.ml.predictor import Predictor

    nivel, _ = Predictor(material="papel")._riesgo(40.0, 49.0)
    assert nivel == "alto"

def test_promedio_del_minuto_supera_umbral():
    muestras = [40.0] * 8 + [21.5] * 22  # 15 s a 2 s dentro de un minuto
    assert sum(muestras) / len(muestras) > 24.0
```

- [ ] **Step 2: Verificar que falla**

Run: `pytest tests/test_simulacion_demo.py -v`
Expected: FAIL con `AttributeError: module 'app.simulation' has no attribute 'activar_riesgo'`.

- [ ] **Step 3: Implementar en `app/simulation.py`**

`DEMO_RIESGO_PATH = settings.data_dir / "logs" / "demo_riesgo.json"` con escritura atómica. `muestra_demo` devuelve `(40.0, 49, 0, 0)` mientras la ventana esté activa. El worker usa `muestra_demo(elapsed)` en lugar de la senoide durante la ventana y conserva el `time.sleep(2)` y `source='serial:simulado'` en ambos casos.

- [ ] **Step 4: Verificar**

Run: `pytest tests/test_simulacion_demo.py -v`
Expected: PASS (3 tests).

- [ ] **Step 5: Commit**

```bash
git add app/simulation.py tests/test_simulacion_demo.py
git commit -m "feat: inyectar 15s de riesgo real desde el simulador"
```

---

### Task 5: `run_ciclo` — encadenamiento, fallback y reanudación

**Files:**
- Create: `app/orchestrator/ciclo.py` (importar agentes a nivel de módulo para permitir monkeypatch)
- Test: `tests/test_ciclo.py` (nuevo)

**Interfaces:**
- Consumes: `SensorAgent`, `AnalystAgent`, `CuratorAgent`, `OrquestadorDeliberacion`, `PlannerAgent`, `ExecutorAgent`, `CuradorOutput`/`Recommendation`, `registrar_ejecucion_agente`, `registrar_evento`, `registrar_ciclo`, `leer_ciclos_pendientes`, `marcar_ciclo`, `estado_riesgo` de Task 4.
- Produces: `run_ciclo(material: str = "papel", ventana_minutos: int = 60, db_path: Path | None = None) -> dict` con `{"trace_id", "riesgo", "agentes": list[str], "decision": str | None, "salida": CuradorOutput | None}`; `reanudar_aprobaciones(db_path: Path | None = None) -> None`; `_fallback_curador(riesgo: str, motivo: str) -> CuradorOutput`.

- [ ] **Step 1: Escribir los cuatro tests (Review Focus 2, 3 y 5)**

```python
from types import SimpleNamespace
from app.llm.schemas import CuradorOutput, Recommendation
from app.orchestrator import ciclo

def _sensor(riesgo):
    class SensorFalso:
        def __init__(self, *a, **k): pass
        def ejecutar(self): return SimpleNamespace(estado="ok", filas=10)
    class AnalystFalso:
        def __init__(self, *a, **k): pass
        def ejecutar(self): return SimpleNamespace(
            riesgo=riesgo, motivo_riesgo="temperatura fuera de rango", trace_id="t1",
            advertencias=[])
    ciclo.SensorAgent = SensorFalso
    ciclo.AnalystAgent = AnalystFalso

def test_ciclo_bajo_no_llama(monkeypatch):
    _sensor("bajo")
    llamadas = []
    monkeypatch.setattr(ciclo, "registrar_ejecucion_agente", lambda **k: llamadas.append(k["agente"]))
    monkeypatch.setattr(ciclo, "registrar_evento", lambda **k: None)
    monkeypatch.setattr(ciclo, "registrar_ciclo", lambda **k: None)
    monkeypatch.setattr(ciclo, "reanudar_aprobaciones", lambda **k: None)
    assert ciclo.run_ciclo()["agentes"] == ["sensor", "analyst"]
    assert llamadas == ["sensor", "analyst"]

def test_ciclo_fallback_genera_aprobacion(monkeypatch):
    _sensor("alto")
    monkeypatch.setattr(ciclo, "verificar_llm", lambda: False)
    monkeypatch.setattr(ciclo, "registrar_ejecucion_agente", lambda **k: None)
    monkeypatch.setattr(ciclo, "registrar_evento", lambda **k: None)
    monkeypatch.setattr(ciclo, "registrar_ciclo", lambda **k: None)
    monkeypatch.setattr(ciclo, "reanudar_aprobaciones", lambda **k: None)
    resultado = ciclo.run_ciclo()
    assert resultado["salida"].recommendations[0].requires_human is True
    assert "control_actuator" in resultado["plan_tareas"]

def test_reanudacion_no_autoaprueba(monkeypatch):
    salida = CuradorOutput(risk_level="alto", summary="x", evidence=[],
        recommendations=[Recommendation(action="ventilar", priority="alta",
                                        deadline="hoy", requires_human=True)],
        confidence=0.0, needs_human=True)
    monkeypatch.setattr(ciclo, "leer_ciclos_pendientes", lambda **k: [
        {"trace_id": "t1", "material": "papel", "riesgo": "alto",
         "motivo": "temperatura", "salida_json": salida.model_dump_json()}])
    def prohibido(*a, **k): raise AssertionError("no debe auto-aprobar")
    monkeypatch.setattr(ciclo.db, "resolver_aprobacion", prohibido)
    trazas = []
    class ExecutorFalso:
        def __init__(self, **k): pass
        def ejecutar(self, plan):
            trazas.append(plan.trace_id)
            return SimpleNamespace(resumen={"estados": {"pendiente_aprobacion": 1}})
    ciclo.ExecutorAgent = ExecutorFalso
    ciclo.reanudar_aprobaciones()
    assert trazas == ["t1"]

def test_ciclo_alto_registra_siete(monkeypatch):
    _sensor("alto")
    registrados = []
    monkeypatch.setattr(ciclo, "verificar_llm", lambda: False)
    monkeypatch.setattr(ciclo, "registrar_ejecucion_agente", lambda **k: registrados.append(k["agente"]))
    monkeypatch.setattr(ciclo, "registrar_evento", lambda **k: None)
    monkeypatch.setattr(ciclo, "registrar_ciclo", lambda **k: None)
    monkeypatch.setattr(ciclo, "reanudar_aprobaciones", lambda **k: None)
    ciclo.run_ciclo()
    assert set(registrados) == {"sensor", "analyst", "curator", "auditor",
                                "planner", "executor", "reporter"}
```

- [ ] **Step 2: Verificar que falla**

Run: `pytest tests/test_ciclo.py -v`
Expected: FAIL con `ModuleNotFoundError: No module named 'app.orchestrator.ciclo'`.

- [ ] **Step 3: Implementar `verificar_llm` y `_fallback_curador`**

`verificar_llm() -> bool` envuelve `OllamaClient.verificar()` en `try/except` y comprueba que el vector store no esté vacío. `_fallback_curador(riesgo, motivo)` devuelve `CuradorOutput` con `risk_level=riesgo`, `summary=motivo`, `evidence=[]`, `confidence=0.0`, `needs_human=True` y una `Recommendation(action="Revisar temperatura y ventilar el depósito", priority="alta", deadline="hoy", requires_human=True)`.

- [ ] **Step 4: Implementar `reanudar_aprobaciones`**

Para cada fila de `leer_ciclos_pendientes`: reconstruir `salida` con `CuradorOutput.model_validate_json(fila["salida_json"])`, re-planificar con `PlannerAgent(material).planificar(riesgo, motivo, salida, trace_id=fila["trace_id"])`, ejecutar con `ExecutorAgent(db_path=...)`, y llamar a `marcar_ciclo(trace_id, "reanudado")` solo cuando el resumen indique que no quedan pendientes. Nunca llamar a `resolver_aprobacion`.

- [ ] **Step 5: Implementar `run_ciclo`**

Sensor → Analyst con el mismo `trace_id`; registrar ciclo; si `riesgo in ("medio","alto")`: `salida = CuratorAgent(...).consultar(...)` si `verificar_llm()` y quedan llamadas del presupuesto, si no `_fallback_curador`; registrar curator/auditor con el mapeo de estados de `main.py`; si `riesgo == "alto"` y hay presupuesto, `OrquestadorDeliberacion.evaluar(...)`; Planner→Executor; registrar `reporter` con un resumen sin escribir archivo. Devolver el dict de Interfaces con `plan_tareas` (lista de `tool`). Degradar `FileNotFoundError` y `sin_servidor` sin propagar.

- [ ] **Step 6: Verificar**

Run: `pytest tests/test_ciclo.py -v`
Expected: PASS (4 tests).

- [ ] **Step 7: Commit**

```bash
git add app/orchestrator/ciclo.py tests/test_ciclo.py
git commit -m "feat: ciclo de siete agentes con fallback y reanudación HITL"
```

---

### Task 6: Scheduler y endpoints de control

**Files:**
- Modify: `app/orchestrator/ciclo.py` (ciclo de vida)
- Modify: `app/main.py:21-32,73-84,285-288` (imports, startup/shutdown, endpoints)
- Test: `tests/test_scheduler.py` (nuevo)

**Interfaces:**
- Consumes: `run_ciclo` (Task 5), `activar_riesgo`/`estado_riesgo` (Task 4), `start_simulator`/`simulator_status` (`app.simulation`).
- Produces: `start_scheduler()`, `stop_scheduler()`, `solicitar_ciclo()`, `estado_ciclo() -> dict`; endpoints `POST /api/curador/demo/riesgo`, `GET /api/curador/demo/riesgo`, `GET /api/curador/ciclo`.

- [ ] **Step 1: Escribir los tests**

```python
import threading, time
from fastapi.testclient import TestClient
from app.orchestrator import ciclo

def test_scheduler_no_solapa(monkeypatch):
    corriendo = threading.Event(); concurrencia = {"max": 0}
    def run_lento(**kwargs):
        concurrencia["max"] += 1; corriendo.wait(0.2); concurrencia["max"] -= 1
        return {"trace_id": "t", "riesgo": "bajo", "agentes": [], "decision": None,
                "salida": None, "plan_tareas": []}
    monkeypatch.setattr(ciclo, "run_ciclo", run_lento)
    ciclo.start_scheduler(intervalo=0.05)
    ciclo.solicitar_ciclo(); ciclo.solicitar_ciclo()
    time.sleep(0.3); ciclo.stop_scheduler()
    assert concurrencia["max"] == 1

def test_endpoint_arranca_simulador_e_inyecta(monkeypatch):
    from app.main import app
    llamadas = []
    monkeypatch.setattr("app.main.simulator_status", lambda: {"active": False})
    monkeypatch.setattr("app.main.start_simulator", lambda: llamadas.append("start"))
    monkeypatch.setattr("app.main.activar_riesgo",
                        lambda segundos: llamadas.append(segundos) or {"activo": True})
    monkeypatch.setattr("app.main.solicitar_ciclo", lambda: llamadas.append("ciclo"))
    r = TestClient(app).post("/api/curador/demo/riesgo", json={"segundos": 15})
    assert r.status_code == 200
    assert llamadas == ["start", 15, "ciclo"]
```

- [ ] **Step 2: Verificar que falla**

Run: `pytest tests/test_scheduler.py -v`
Expected: FAIL con `AttributeError: module 'app.orchestrator.ciclo' has no attribute 'start_scheduler'`.

- [ ] **Step 3: Implementar el scheduler**

Hilo `daemon` con `threading.Lock` y flag de solicitud; `start_scheduler(intervalo: float | None = None)`, `stop_scheduler()`, `solicitar_ciclo()`, `estado_ciclo()` con `{"habilitado","activo","solicitado","ciclos","ultimo_trace_id","ultimo_riesgo"}`. Un solo ciclo a la vez; excepciones de `run_ciclo` se registran y no matan el hilo.

- [ ] **Step 4: Implementar endpoints en `app/main.py`**

Importar a nivel de módulo `activar_riesgo`, `estado_riesgo`, `start_simulator`, `simulator_status`, `solicitar_ciclo`, `estado_ciclo`. `startup` inicia el scheduler si `settings.ciclo_habilitado`; `shutdown` detiene simulador y scheduler. `POST /demo/riesgo` arranca el simulador si no está activo, activa la ventana y solicita ciclo, sin devolver el riesgo. `GET /demo/riesgo` y `GET /ciclo` devuelven estado.

- [ ] **Step 5: Verificar**

Run: `pytest tests/test_scheduler.py -v`
Expected: PASS (2 tests).

- [ ] **Step 6: Commit**

```bash
git add app/orchestrator/ciclo.py app/main.py tests/test_scheduler.py
git commit -m "feat: scheduler del ciclo y endpoint de inyección de riesgo"
```

---

### Task 7: Botón en el panel y cliente API

**Files:**
- Modify: `app/services/api_client.py:147-161`
- Modify: `dashboard/app.py:284-296`
- Modify: `dashboard/templates/index.html:115-118`
- Test: `tests/test_demo_button.py` (nuevo)

**Interfaces:**
- Consumes: `POST /api/curador/demo/riesgo` (Task 6).
- Produces: `CuradorApiClient.demo_riesgo(segundos: int = 15) -> dict`, `demo_riesgo_estado()`, `ciclo_estado()`, `get_deliberacion(trace_id=None)`; ruta Flask `POST /demo-riesgo`.

- [ ] **Step 1: Escribir el test**

```python
def test_boton_inyecta_15_segundos(monkeypatch):
    from dashboard import app as dashboard_app
    llamadas = []
    monkeypatch.setattr(dashboard_app.dashboard_service.api, "demo_riesgo",
                        lambda segundos: llamadas.append(segundos) or {"ok": True})
    response = dashboard_app.app.test_client().post("/demo-riesgo")
    assert response.status_code == 302
    assert llamadas == [15]
```

- [ ] **Step 2: Verificar que falla**

Run: `pytest tests/test_demo_button.py -v`
Expected: FAIL con `AttributeError: 'CuradorApiClient' object has no attribute 'demo_riesgo'`.

- [ ] **Step 3: Implementar**

Métodos del cliente con `_post`/`_get`; ruta Flask `POST /demo-riesgo` que llama a `demo_riesgo(15)`, hace `flash` y redirige a `#simulacion`; en `index.html`, junto al formulario de `/simulacion`, un `<form method="post" action="/demo-riesgo">` con botón **«Inyectar riesgo (15 s)»**. Sin widget de valor de riesgo.

- [ ] **Step 4: Verificar**

Run: `pytest tests/test_demo_button.py -v`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add app/services/api_client.py dashboard/app.py dashboard/templates/index.html tests/test_demo_button.py
git commit -m "feat: botón de demostración para inyectar riesgo desde el panel"
```

---

### Task 8: Verificación final

**Files:** ninguno nuevo; ajustes mínimos si falla una prueba heredada.

- [ ] **Step 1: Suite completa**

Run: `pytest -q`
Expected: PASS. Si falla `tests/test_api.py` o `tests/test_llm_client.py`, corregir solo la regresión introducida.

- [ ] **Step 2: Comprobación de importación**

Run: `python -c "import app.main, app.orchestrator.ciclo, app.orchestrator.machine; print('ok')"`
Expected: `ok`.

- [ ] **Step 3: Humo manual de la demo**

1. Activar entorno de prueba (o dejar que lo haga el botón).
2. Pulsar «Inyectar riesgo (15 s)».
3. Observar en la timeline: siete agentes con la misma traza; aprobación pendiente para `control_actuator`.

- [ ] **Step 4: Commit de ajustes (si los hubo)**

```bash
git add -A
git commit -m "test: verificar ciclo automático y demo de riesgo"
```
