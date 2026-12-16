"""Control del proceso de telemetría simulada para el entorno de pruebas."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import threading
from datetime import datetime, timedelta, timezone
from pathlib import Path

from app.config import settings

STATUS_PATH = settings.data_dir / "logs" / "simulator_status.json"
DEMO_RIESGO_PATH = settings.data_dir / "logs" / "demo_riesgo.json"
_lock = threading.Lock()
_process: subprocess.Popen | None = None


def _read_status() -> dict:
    try:
        return json.loads(STATUS_PATH.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"sent": 0, "last_sent": None}


def simulator_status() -> dict:
    with _lock:
        active = bool(_process and _process.poll() is None)
        detail = _read_status()
        return {"active": active, "source": "serial:simulado", "interval_seconds": 2,
                "sent": detail.get("sent", 0), "last_sent": detail.get("last_sent")}


def start_simulator() -> dict:
    global _process
    with _lock:
        if _process and _process.poll() is None:
            detail = _read_status()
            return {"active": True, "source": "serial:simulado", "interval_seconds": 2,
                    "sent": detail.get("sent", 0), "last_sent": detail.get("last_sent")}
        STATUS_PATH.parent.mkdir(parents=True, exist_ok=True)
        STATUS_PATH.write_text(json.dumps({"sent": 0, "last_sent": None}), encoding="utf-8")
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        _process = subprocess.Popen(
            [sys.executable, "-m", "app.simulation", "--worker"],
            cwd=Path(__file__).resolve().parents[1],
            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            creationflags=flags,
        )
        return {"active": True, "source": "serial:simulado", "interval_seconds": 2,
                "sent": 0, "last_sent": None}


def stop_simulator() -> dict:
    global _process
    with _lock:
        process = _process
        if process and process.poll() is None:
            process.terminate()
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=2)
        _process = None
        detail = _read_status()
        return {"active": False, "source": "serial:simulado", "interval_seconds": 2,
                "sent": detail.get("sent", 0), "last_sent": detail.get("last_sent")}


def _read_demo_riesgo() -> dict:
    try:
        return json.loads(DEMO_RIESGO_PATH.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"until": None}


def _write_demo_riesgo(until_iso: str | None) -> None:
    DEMO_RIESGO_PATH.parent.mkdir(parents=True, exist_ok=True)
    tmp = DEMO_RIESGO_PATH.with_suffix(".tmp")
    tmp.write_text(json.dumps({"until": until_iso}), encoding="utf-8")
    os.replace(tmp, DEMO_RIESGO_PATH)


def ventana_activa(ahora: datetime | None = None) -> bool:
    ahora = ahora or datetime.now(timezone.utc)
    data = _read_demo_riesgo()
    if data.get("until") is None:
        return False
    until = datetime.fromisoformat(data["until"])
    if until.tzinfo is None:
        until = until.replace(tzinfo=timezone.utc)
    return ahora < until


def muestra_demo(elapsed: float, ahora: datetime | None = None) -> tuple[float, float, int, int] | None:
    """Devuelve la muestra de riesgo si la ventana está activa, si no None."""
    if not ventana_activa(ahora):
        return None
    return (
        settings.demo_riesgo_temperatura_c,
        49.0,
        0,
        0,
    )


def estado_riesgo(ahora: datetime | None = None) -> dict:
    ahora = ahora or datetime.now(timezone.utc)
    data = _read_demo_riesgo()
    if data.get("until") is None:
        return {"activo": False, "until": None}
    until = datetime.fromisoformat(data["until"])
    if until.tzinfo is None:
        until = until.replace(tzinfo=timezone.utc)
    return {"activo": ahora < until, "until": data["until"]}


def activar_riesgo(segundos: int | None = None, ahora: datetime | None = None) -> dict:
    ahora = ahora or datetime.now(timezone.utc)
    segundos = segundos or settings.demo_riesgo_segundos
    until = ahora + timedelta(seconds=segundos)
    _write_demo_riesgo(until.isoformat())
    return {"activo": True, "until": until.isoformat()}


def _run_worker() -> None:
    """Proceso hijo: inserta una muestra marcada cada dos segundos."""
    import math
    import sqlite3
    import time
    from datetime import datetime, timezone

    start = time.monotonic()
    sequence = 0
    sent = 0
    while True:
        elapsed = time.monotonic() - start
        ahora = datetime.now(timezone.utc)
        demo = muestra_demo(elapsed, ahora=ahora)
        if demo is not None:
            temperature_c, humidity_pct, light_raw, pir = demo
        else:
            sample = (21.5 + 1.2 * math.sin(elapsed / 38),
                      49 + 7 * math.sin(elapsed / 53 + 0.8),
                      int(math.sin(elapsed / 17) > 0.5), int(math.sin(elapsed / 31) > 0.93))
            temperature_c, humidity_pct, light_raw, pir = sample
        stamp = datetime.now(timezone.utc).isoformat(timespec="microseconds")
        with sqlite3.connect(str(settings.base_db_path), timeout=10) as con:
            con.execute("PRAGMA busy_timeout=10000")
            con.execute("""INSERT INTO measurements
                (timestamp_utc, temperature_c, humidity_pct, light_raw, pir, uptime_ms, seq, source)
                VALUES (?, ?, ?, ?, ?, ?, ?, 'serial:simulado')""",
                (stamp, temperature_c, humidity_pct, light_raw, pir, int(elapsed * 1000), sequence))
        sent += 1
        sequence += 1
        tmp = STATUS_PATH.with_suffix(".tmp")
        tmp.write_text(json.dumps({"sent": sent, "last_sent": stamp}), encoding="utf-8")
        os.replace(tmp, STATUS_PATH)
        time.sleep(2)


if __name__ == "__main__" and "--worker" in sys.argv:
    _run_worker()
