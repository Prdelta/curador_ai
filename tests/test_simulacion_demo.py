"""Ventana de riesgo en el simulador para la demo."""

from datetime import datetime, timedelta, timezone

from app.ml.predictor import Predictor


def test_inyeccion_supera_perfil_papel():
    nivel, _ = Predictor(material="papel")._riesgo(40.0, 49.0)
    assert nivel == "alto"


def test_promedio_del_minuto_supera_umbral():
    muestras = [40.0] * 8 + [21.5] * 22  # 15 s a 2 s dentro de un minuto
    assert sum(muestras) / len(muestras) > 24.0


def test_ventana_de_riesgo_expira(tmp_path, monkeypatch):
    from app import simulation

    monkeypatch.setattr(simulation, "DEMO_RIESGO_PATH", tmp_path / "demo_riesgo.json")
    ahora = datetime(2026, 12, 16, 12, 0, tzinfo=timezone.utc)

    activo = simulation.activar_riesgo(15, ahora=ahora)
    assert activo["activo"] is True
    assert simulation.muestra_demo(0, ahora=ahora) == (40.0, 49, 0, 0)
    assert simulation.estado_riesgo(ahora=ahora)["activo"] is True

    despues = ahora + timedelta(seconds=16)
    assert simulation.muestra_demo(16, ahora=despues) is None
    assert simulation.estado_riesgo(ahora=despues)["activo"] is False
