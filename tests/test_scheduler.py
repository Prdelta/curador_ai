"""Pruebas del scheduler del ciclo y del endpoint de inyección de riesgo."""

import threading
import time
from fastapi.testclient import TestClient


def test_scheduler_no_solapa(monkeypatch):
    from app.orchestrator import ciclo

    corriendo = threading.Event()
    concurrencia = {"current": 0, "max": 0}

    def run_lento(**kwargs):
        concurrencia["current"] += 1
        if concurrencia["current"] > concurrencia["max"]:
            concurrencia["max"] = concurrencia["current"]
        corriendo.wait(0.5)
        concurrencia["current"] -= 1
        return {"trace_id": "t", "riesgo": "bajo", "agentes": [], "decision": None,
                "salida": None, "plan_tareas": []}

    monkeypatch.setattr(ciclo, "run_ciclo", run_lento)
    monkeypatch.setattr(ciclo, "reanudar_aprobaciones", lambda *a, **k: None)
    monkeypatch.setattr(ciclo, "_ciclo_habilitado", lambda: True)
    ciclo.start_scheduler(intervalo=0.05)
    ciclo.solicitar_ciclo()
    ciclo.solicitar_ciclo()
    time.sleep(1.0)
    ciclo.stop_scheduler()
    assert concurrencia["max"] == 1, f"Expected max 1 concurrent, got {concurrencia['max']}"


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
