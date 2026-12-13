"""Endpoints de deliberación: solo lectura, nunca disparan LLM."""

from fastapi.testclient import TestClient

from app.db import inicializar_tablas, registrar_deliberacion
from app.main import app

client = TestClient(app)


def test_estado_no_dispara_deliberacion(monkeypatch):
    """GET /estado no instancia el orquestador: cero coste LLM."""
    llamadas = []

    class _OrqFalso:
        def __init__(self, *args, **kwargs):
            llamadas.append(True)
            raise RuntimeError("el orquestador no debería ejecutarse en /estado")

    monkeypatch.setattr(
        "app.main.OrquestadorDeliberacion", _OrqFalso, raising=False
    )

    monkeypatch.setattr(
        "app.db.settings.base_db_path",
        __import__("pathlib").Path("/tmp/no_existe_delib.sqlite3"),
        raising=False,
    )

    respuesta = client.get("/api/curador/estado")
    assert respuesta.status_code == 200
    assert respuesta.json()["deliberacion"] is None
    assert llamadas == []


def test_deliberacion_endpoint_sin_base_devuelve_null():
    """Sin base: el endpoint de deliberación devuelve null, no 500."""
    import pathlib

    monkeypatch_db = __import__("pathlib").Path("/tmp/no_existe_delib2.sqlite3")
    from app import db as app_db

    app_db.settings.base_db_path = monkeypatch_db

    respuesta = client.get("/api/curador/deliberacion")
    assert respuesta.status_code == 200
    assert respuesta.json() is None


def test_deliberacion_endpoint_lee_ultima(tmp_path, monkeypatch):
    """Con base: devuelve la última deliberación agrupada por trace_id."""
    db = tmp_path / "mediciones.sqlite3"
    db.touch()
    inicializar_tablas(path=db)

    registrar_deliberacion(
        "trace-api", 1, "analyst",
        {"agente": "analyst", "riesgo": "alto", "confianza": 0.8},
        "inicio",
        path=db,
    )
    registrar_deliberacion(
        "trace-api", 2, "auditor", None, "final:decision", path=db
    )

    monkeypatch.setattr("app.db.settings.base_db_path", db)

    respuesta = client.get("/api/curador/deliberacion")
    assert respuesta.status_code == 200
    datos = respuesta.json()
    assert datos["trace_id"] == "trace-api"
    assert len(datos["rondas"]) == 2
    assert datos["veredicto"] == "final:decision"


def test_deliberacion_endpoint_por_trace_id(tmp_path, monkeypatch):
    """Filtrado por trace_id específico."""
    db = tmp_path / "mediciones.sqlite3"
    db.touch()
    inicializar_tablas(path=db)

    registrar_deliberacion(
        "trace-a", 1, "analyst", {"riesgo": "alto"}, "inicio", path=db
    )
    registrar_deliberacion(
        "trace-b", 1, "analyst", {"riesgo": "medio"}, "inicio", path=db
    )

    monkeypatch.setattr("app.db.settings.base_db_path", db)

    respuesta = client.get("/api/curador/deliberacion?trace_id=trace-b")
    assert respuesta.status_code == 200
    datos = respuesta.json()
    assert datos["trace_id"] == "trace-b"
    assert datos["rondas"][0]["agente"] == "analyst"
    assert datos["rondas"][0]["posicion"]["riesgo"] == "medio"
