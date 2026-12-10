"""Pruebas de los endpoints con TestClient (sin iniciar la API)."""

from __future__ import annotations

from fastapi.testclient import TestClient

from app.db import inicializar_tablas, solicitar_aprobacion
from app.main import app

client = TestClient(app)


def test_health():
    respuesta = client.get("/health")
    assert respuesta.status_code == 200
    assert respuesta.json()["status"] == "ok"


def test_aprobar_endpoint(tmp_path, monkeypatch):
    db = tmp_path / "mediciones.sqlite3"
    db.touch()
    inicializar_tablas(db)
    monkeypatch.setattr("app.db.settings.base_db_path", db)

    solicitud = solicitar_aprobacion("traza::T1::control_actuator", path=db)
    respuesta = client.post(
        "/api/curador/aprobar",
        json={"solicitud_id": solicitud, "decision": "aprobado", "por": "Tester"},
    )
    assert respuesta.status_code == 200
    assert respuesta.json()["ok"] is True

    listado = client.get("/api/curador/aprobaciones").json()["aprobaciones"]
    assert any(a["id"] == solicitud and a["status"] == "aprobado" for a in listado)


def test_aprobar_solicitud_inexistente(tmp_path, monkeypatch):
    db = tmp_path / "mediciones.sqlite3"
    db.touch()
    inicializar_tablas(db)
    monkeypatch.setattr("app.db.settings.base_db_path", db)

    respuesta = client.post(
        "/api/curador/aprobar",
        json={"solicitud_id": 9999, "decision": "rechazado", "por": "Tester"},
    )
    assert respuesta.status_code == 404


def test_estado_sin_datos(tmp_path, monkeypatch):
    # Base vacía: el endpoint debe responder con riesgo bajo y sin eventos
    monkeypatch.setattr("app.db.settings.base_db_path", tmp_path / "no_existe.sqlite3")
    respuesta = client.get("/api/curador/estado")
    assert respuesta.status_code == 200
    datos = respuesta.json()
    assert datos["sensor"]["estado"] == "sin_datos"
    assert datos["ultimo_evento"] is None


def test_agentes_y_eventos(tmp_path, monkeypatch):
    monkeypatch.setattr("app.db.settings.base_db_path", tmp_path / "no_existe.sqlite3")
    agentes = client.get("/api/curador/agentes").json()["agentes"]
    nombres = {a["nombre"] for a in agentes}
    assert {"sensor", "curator", "planner", "executor"} <= nombres
    assert client.get("/api/curador/eventos").json()["eventos"] == []
