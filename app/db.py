"""Conexión a la base de datos del proyecto base `conservacion_esp32`.

Reutiliza la misma SQLite WAL (`data/mediciones.sqlite3`) sin modificar la tabla
`measurements`. Añade las tablas nuevas definidas en la Sección 5.4 del plan:

- events: trazabilidad de eventos del sistema y agentes
- agent_runs: ejecución de cada agente (input, output, tokens, latencia, estado)
- reports: informes generados (diario/semanal)
- approvals: aprobaciones/rechazos de acciones humanas (HITL)
"""

from __future__ import annotations

import json
import sqlite3
import uuid
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path

from app.config import settings

TABLAS_NUEVAS = """
CREATE TABLE IF NOT EXISTS events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    timestamp_utc TEXT NOT NULL,
    type TEXT NOT NULL,
    severity TEXT NOT NULL,
    agent TEXT,
    payload TEXT,
    trace_id TEXT
);
CREATE INDEX IF NOT EXISTS idx_events_time ON events(timestamp_utc);
CREATE INDEX IF NOT EXISTS idx_events_trace ON events(trace_id);

CREATE TABLE IF NOT EXISTS agent_runs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    trace_id TEXT NOT NULL,
    agent TEXT NOT NULL,
    input_hash TEXT,
    output TEXT,
    tokens INTEGER,
    latency_ms INTEGER,
    model TEXT,
    status TEXT NOT NULL,
    created_at_utc TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_agent_runs_trace ON agent_runs(trace_id);
CREATE INDEX IF NOT EXISTS idx_agent_runs_agent ON agent_runs(agent);

CREATE TABLE IF NOT EXISTS reports (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    date TEXT NOT NULL,
    path TEXT,
    summary TEXT,
    citations TEXT,
    created_at_utc TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_reports_date ON reports(date);

CREATE TABLE IF NOT EXISTS approvals (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    action TEXT NOT NULL,
    status TEXT NOT NULL,
    requested_by TEXT,
    approved_by TEXT,
    timestamp_utc TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_approvals_status ON approvals(status);

CREATE TABLE IF NOT EXISTS deliberaciones (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    trace_id TEXT NOT NULL,
    ronda INTEGER NOT NULL,
    agente TEXT NOT NULL,
    posicion TEXT,
    veredicto TEXT,
    timestamp_utc TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_deliberaciones_trace ON deliberaciones(trace_id);

CREATE TABLE IF NOT EXISTS ciclos (
    trace_id TEXT PRIMARY KEY,
    material TEXT NOT NULL,
    riesgo TEXT NOT NULL,
    motivo TEXT,
    salida_json TEXT,
    estado TEXT NOT NULL,
    created_at_utc TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_ciclos_estado ON ciclos(estado);
"""

EVENT_SISTEMA = "sistema"
EVENT_AGENTE = "agente"
EVENT_ALERTA = "alerta"
EVENT_APROBACION = "aprobacion"

SEVERIDAD_INFO = "info"
SEVERIDAD_ADVERTENCIA = "advertencia"
SEVERIDAD_ERROR = "error"


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="microseconds")


def connect(path: Path | None = None) -> sqlite3.Connection:
    path = path or settings.base_db_path
    if not path.exists():
        raise FileNotFoundError(
            f"La base de datos del proyecto base no existe: {path}\n"
            "Inicia primero el colector de `conservacion_esp32` para crearla."
        )
    con = sqlite3.connect(str(path), timeout=15)
    con.execute("PRAGMA busy_timeout=15000")
    con.row_factory = sqlite3.Row
    return con


def inicializar_tablas(path: Path | None = None) -> None:
    """Crea las tablas nuevas si no existen. No toca `measurements`."""
    path = path or settings.base_db_path
    if not path.exists():
        raise FileNotFoundError(
            f"La base de datos del proyecto base no existe: {path}\n"
            "Inicia primero el colector de `conservacion_esp32` para crearla."
        )
    with closing(connect(path)) as con, con:
        con.executescript(TABLAS_NUEVAS)


def registrar_evento(
    tipo: str,
    severidad: str,
    agente: str | None = None,
    payload: str | None = None,
    trace_id: str | None = None,
    path: Path | None = None,
) -> int:
    """Inserta un evento en la tabla `events`. Devuelve el id insertado."""
    path = path or settings.base_db_path
    trace_id = trace_id or str(uuid.uuid4())
    with closing(connect(path)) as con, con:
        cur = con.execute(
            """INSERT INTO events
               (timestamp_utc, type, severity, agent, payload, trace_id)
               VALUES (?, ?, ?, ?, ?, ?)""",
            (utc_now(), tipo, severidad, agente, payload, trace_id),
        )
        return cur.lastrowid


def registrar_ejecucion_agente(
    trace_id: str,
    agente: str,
    input_hash: str | None,
    output: str | None,
    tokens: int | None,
    latency_ms: int | None,
    modelo: str | None,
    estado: str,
    path: Path | None = None,
) -> int:
    """Inserta una ejecución de agente en `agent_runs`. Devuelve el id."""
    path = path or settings.base_db_path
    with closing(connect(path)) as con, con:
        cur = con.execute(
            """INSERT INTO agent_runs
               (trace_id, agent, input_hash, output, tokens, latency_ms, model, status, created_at_utc)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (trace_id, agente, input_hash, output, tokens, latency_ms, modelo, estado, utc_now()),
        )
        return cur.lastrowid


def registrar_aprobacion(
    accion: str,
    estado: str,
    solicitado_por: str | None,
    aprobado_por: str | None,
    path: Path | None = None,
) -> int:
    """Inserta una aprobación/rechazo en `approvals`. Devuelve el id."""
    path = path or settings.base_db_path
    with closing(connect(path)) as con, con:
        cur = con.execute(
            """INSERT INTO approvals
               (action, status, requested_by, approved_by, timestamp_utc)
               VALUES (?, ?, ?, ?, ?)""",
            (accion, estado, solicitado_por, aprobado_por, utc_now()),
        )
        return cur.lastrowid


def clave_aprobacion(trace_id: str, task_id: str, tool: str) -> str:
    """Clave estable para emparejar una tarea con su aprobación."""
    return f"{trace_id}::{task_id}::{tool}"


def solicitar_aprobacion(
    accion: str,
    solicitado_por: str = "planner",
    path: Path | None = None,
) -> int:
    """Crea una solicitud de aprobación pendiente. Devuelve su id."""
    return registrar_aprobacion(
        accion=accion, estado="pendiente", solicitado_por=solicitado_por,
        aprobado_por=None, path=path,
    )


def resolver_aprobacion(
    aprobacion_id: int, estado: str, aprobado_por: str, path: Path | None = None
) -> bool:
    """Aprueba o rechaza una solicitud pendiente. Devuelve si se actualizó."""
    if estado not in ("aprobado", "rechazado"):
        raise ValueError("estado debe ser 'aprobado' o 'rechazado'")
    path = path or settings.base_db_path
    with closing(connect(path)) as con, con:
        cur = con.execute(
            """UPDATE approvals SET status = ?, approved_by = ?
               WHERE id = ? AND status = 'pendiente'""",
            (estado, aprobado_por, aprobacion_id),
        )
        return cur.rowcount > 0


def obtener_aprobacion(accion: str, path: Path | None = None) -> dict | None:
    """Devuelve la última resolución/solicitud para una clave de tarea."""
    path = path or settings.base_db_path
    with closing(connect(path)) as con:
        fila = con.execute(
            """SELECT id, action, status, requested_by, approved_by, timestamp_utc
               FROM approvals WHERE action = ? ORDER BY id DESC LIMIT 1""",
            (accion,),
        ).fetchone()
    return dict(fila) if fila else None


def marcar_aprobacion_ejecutada(aprobacion_id: int, path: Path | None = None) -> bool:
    """Marca una aprobación consumida tras ejecutar correctamente su acción."""
    path = path or settings.base_db_path
    with closing(connect(path)) as con, con:
        cur = con.execute(
            "UPDATE approvals SET status = 'ejecutado' WHERE id = ? AND status = 'aprobado'",
            (aprobacion_id,),
        )
        return cur.rowcount > 0


def listar_aprobaciones(
    estado: str | None = None, path: Path | None = None
) -> list[dict]:
    """Lista aprobaciones, opcionalmente filtradas por estado."""
    path = path or settings.base_db_path
    consulta = """SELECT id, action, status, requested_by, approved_by, timestamp_utc
                  FROM approvals"""
    params: tuple = ()
    if estado:
        consulta += " WHERE status = ?"
        params = (estado,)
    consulta += " ORDER BY id DESC"
    with closing(connect(path)) as con:
        return [dict(fila) for fila in con.execute(consulta, params).fetchall()]


def leer_ultimo_evento(path: Path | None = None) -> dict | None:
    """Devuelve el último evento registrado (para el estado del panel)."""
    path = path or settings.base_db_path
    if not path.exists():
        return None
    with closing(connect(path)) as con:
        fila = con.execute(
            """SELECT id, timestamp_utc, type, severity, agent, payload, trace_id
               FROM events ORDER BY id DESC LIMIT 1"""
        ).fetchone()
    return dict(fila) if fila else None


def leer_ejecuciones_agente(
    trace_id: str | None = None,
    limite: int = 100,
    path: Path | None = None,
) -> list[dict]:
    """Lee las ejecuciones reales de agentes, opcionalmente por traza."""
    path = path or settings.base_db_path
    if not path.exists():
        return []
    limite = max(1, min(int(limite), 500))
    consulta = """SELECT id, trace_id, agent, input_hash, output, tokens,
                         latency_ms, model, status, created_at_utc
                  FROM agent_runs"""
    params: tuple = ()
    if trace_id:
        consulta += " WHERE trace_id = ?"
        params = (trace_id,)
    consulta += " ORDER BY id DESC LIMIT ?"
    params += (limite,)
    with closing(connect(path)) as con:
        filas = con.execute(consulta, params).fetchall()
    return [dict(fila) for fila in filas]


def leer_eventos_del_dia(fecha: str | None = None, path: Path | None = None) -> list[dict]:
    """Eventos de una fecha (YYYY-MM-DD UTC); por defecto, hoy."""
    from datetime import datetime, timezone

    fecha = fecha or datetime.now(timezone.utc).strftime("%Y-%m-%d")
    path = path or settings.base_db_path
    if not path.exists():
        return []
    with closing(connect(path)) as con:
        filas = con.execute(
            """SELECT id, timestamp_utc, type, severity, agent, payload, trace_id
               FROM events WHERE substr(timestamp_utc, 1, 10) = ? ORDER BY id""",
            (fecha,),
        ).fetchall()
    return [dict(fila) for fila in filas]


def leer_ultima_medicion(path: Path | None = None) -> dict | None:
    """Lee la última medición real de la tabla `measurements` del proyecto base."""
    path = path or settings.base_db_path
    if not path.exists():
        return None
    with closing(connect(path)) as con:
        fila = con.execute(
            """SELECT timestamp_utc, temperature_c, humidity_pct, light_raw, pir, source
               FROM measurements
               WHERE (source = 'serial' OR source LIKE 'serial:%')
               ORDER BY timestamp_utc DESC, id DESC
               LIMIT 1"""
        ).fetchone()
    return dict(fila) if fila else None


def resumen_base(path: Path | None = None) -> dict:
    """Resumen de la base del proyecto base: filas, primera/última, DHT inválido."""
    path = path or settings.base_db_path
    if not path.exists():
        return {"filas": 0, "primera": None, "ultima": None, "dht_invalido": 0}
    with closing(connect(path)) as con:
        fila = con.execute(
            """SELECT COUNT(*),
                      MAX(timestamp_utc),
                      MIN(timestamp_utc),
                      COALESCE(SUM(temperature_c IS NULL OR humidity_pct IS NULL), 0)
               FROM measurements
               WHERE (source = 'serial' OR source LIKE 'serial:%')"""
        ).fetchone()
    return {
        "filas": fila[0],
        "ultima": fila[1],
        "primera": fila[2],
        "dht_invalido": fila[3],
    }


def registrar_deliberacion(
    trace_id: str,
    ronda: int,
    agente: str,
    posicion: dict | None,
    veredicto: str | None,
    path: Path | None = None,
) -> None:
    """Registra una ronda de deliberación de un trace."""
    path = path or settings.base_db_path
    with closing(connect(path)) as con, con:
        con.execute(
            """INSERT INTO deliberaciones
               (trace_id, ronda, agente, posicion, veredicto, timestamp_utc)
               VALUES (?, ?, ?, ?, ?, ?)""",
            (
                trace_id,
                ronda,
                agente,
                json.dumps(posicion, ensure_ascii=False) if posicion is not None else None,
                veredicto,
                utc_now(),
            ),
        )


def leer_deliberaciones(
    trace_id: str | None = None, path: Path | None = None
) -> list[dict]:
    """Lee rondas de deliberación, opcionalmente filtradas por trace_id."""
    path = path or settings.base_db_path
    if not path.exists():
        return []
    consulta = """SELECT trace_id, ronda, agente, posicion, veredicto, timestamp_utc
                  FROM deliberaciones"""
    params: tuple = ()
    if trace_id:
        consulta += " WHERE trace_id = ?"
        params = (trace_id,)
    consulta += " ORDER BY id"
    with closing(connect(path)) as con:
        filas = con.execute(consulta, params).fetchall()
    resultados = []
    for fila in filas:
        dato = dict(fila)
        dato["posicion"] = (
            json.loads(dato["posicion"]) if dato["posicion"] is not None else None
        )
        resultados.append(dato)
    return resultados


def leer_ultima_deliberacion(path: Path | None = None) -> dict | None:
    """Devuelve la última deliberación agrupada por trace_id."""
    path = path or settings.base_db_path
    if not path.exists():
        return None
    with closing(connect(path)) as con:
        fila = con.execute(
            "SELECT trace_id FROM deliberaciones ORDER BY id DESC LIMIT 1"
        ).fetchone()
    if not fila:
        return None
    trace_id = fila["trace_id"]
    rondas = leer_deliberaciones(trace_id=trace_id, path=path)
    return {
        "trace_id": trace_id,
        "rondas": [
            {
                "agente": ronda["agente"],
                "posicion": ronda["posicion"],
                "veredicto": ronda["veredicto"],
            }
            for ronda in rondas
        ],
        "veredicto": rondas[-1]["veredicto"] if rondas else None,
    }


def registrar_ciclo(
    trace_id: str,
    material: str,
    riesgo: str,
    motivo: str,
    salida_json: str,
    estado: str = "pendiente",
    path: Path | None = None,
) -> None:
    """Persiste el contexto de un ciclo para poder reanudar sus aprobaciones."""
    path = path or settings.base_db_path
    with closing(connect(path)) as con, con:
        con.execute(
            """INSERT OR REPLACE INTO ciclos
               (trace_id, material, riesgo, motivo, salida_json, estado, created_at_utc)
               VALUES (?, ?, ?, ?, ?, ?, ?)""",
            (trace_id, material, riesgo, motivo, salida_json, estado, utc_now()),
        )


def leer_ciclos_pendientes(path: Path | None = None) -> list[dict]:
    """Ciclos con aprobaciones todavía pendientes."""
    path = path or settings.base_db_path
    if not path.exists():
        return []
    with closing(connect(path)) as con:
        filas = con.execute(
            "SELECT * FROM ciclos WHERE estado = 'pendiente' ORDER BY created_at_utc"
        ).fetchall()
    return [dict(fila) for fila in filas]


def marcar_ciclo(
    trace_id: str, estado: str, path: Path | None = None
) -> None:
    """Actualiza el estado de un ciclo persistido."""
    path = path or settings.base_db_path
    with closing(connect(path)) as con, con:
        con.execute(
            "UPDATE ciclos SET estado = ? WHERE trace_id = ?", (estado, trace_id)
        )
