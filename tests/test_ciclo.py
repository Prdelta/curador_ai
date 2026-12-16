"""Pruebas del ciclo automático de los siete agentes."""

from types import SimpleNamespace
from app.llm.schemas import CuradorOutput, Recommendation
from app.orchestrator import ciclo


def _sensor(riesgo):
    class SensorFalso:
        def __init__(self, *a, **k):
            pass

        def ejecutar(self):
            return SimpleNamespace(estado="ok", filas=10)

    class AnalystFalso:
        def __init__(self, *a, **k):
            pass

        def ejecutar(self):
            return SimpleNamespace(
                riesgo=riesgo,
                motivo_riesgo="temperatura fuera de rango",
                trace_id="t1",
                advertencias=[],
            )

    ciclo.SensorAgent = SensorFalso
    ciclo.AnalystAgent = AnalystFalso


def _mock_db_funcs(monkeypatch):
    monkeypatch.setattr(ciclo, "registrar_ejecucion_agente", lambda *a, **k: None)
    monkeypatch.setattr(ciclo, "registrar_evento", lambda *a, **k: None)
    monkeypatch.setattr(ciclo, "registrar_ciclo", lambda *a, **k: None)
    monkeypatch.setattr(ciclo, "reanudar_aprobaciones", lambda *a, **k: None)


def test_ciclo_bajo_no_llama(monkeypatch):
    _sensor("bajo")
    _mock_db_funcs(monkeypatch)
    llamadas = []
    monkeypatch.setattr(ciclo, "registrar_ejecucion_agente", lambda *a, **k: llamadas.append(k["agente"]))
    assert ciclo.run_ciclo()["agentes"] == ["sensor", "analyst"]
    assert llamadas == ["sensor", "analyst"]


def test_ciclo_fallback_genera_aprobacion(monkeypatch):
    _sensor("alto")
    monkeypatch.setattr(ciclo, "verificar_llm", lambda *a, **k: False)
    _mock_db_funcs(monkeypatch)
    resultado = ciclo.run_ciclo()
    assert resultado["salida"].recommendations[0].requires_human is True
    assert "control_actuator" in resultado["plan_tareas"]


def test_reanudacion_no_autoaprueba(monkeypatch, tmp_path):
    from app.db import inicializar_tablas
    db = tmp_path / "mediciones.sqlite3"
    db.touch()
    inicializar_tablas(path=db)

    salida = CuradorOutput(
        risk_level="alto",
        summary="x",
        evidence=[],
        recommendations=[
            Recommendation(action="ventilar", priority="alta", deadline="hoy", requires_human=True)
        ],
        confidence=0.0,
        needs_human=True,
    )
    monkeypatch.setattr(ciclo, "leer_ciclos_pendientes", lambda *a, **k: [
        {"trace_id": "t1", "material": "papel", "riesgo": "alto",
         "motivo": "temperatura", "salida_json": salida.model_dump_json()}])

    trazas = []

    class ExecutorFalso:
        def __init__(self, **k):
            pass

        def ejecutar(self, plan):
            trazas.append(plan.trace_id)
            return SimpleNamespace(resumen={"estados": {"pendiente_aprobacion": 1}})

    ciclo.ExecutorAgent = ExecutorFalso
    ciclo.reanudar_aprobaciones(db_path=db)
    assert trazas == ["t1"]


def test_ciclo_alto_registra_siete(monkeypatch):
    _sensor("alto")
    monkeypatch.setattr(ciclo, "verificar_llm", lambda *a, **k: False)
    _mock_db_funcs(monkeypatch)
    registrados = []
    monkeypatch.setattr(ciclo, "registrar_ejecucion_agente", lambda *a, **k: registrados.append(k["agente"]))
    ciclo.run_ciclo()
    assert set(registrados) == {"sensor", "analyst", "curator", "auditor",
                                "planner", "executor", "reporter"}
