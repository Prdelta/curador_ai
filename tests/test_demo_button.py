"""Prueba del botón de demostración en el panel."""

def test_boton_inyecta_15_segundos(monkeypatch):
    from dashboard import app as dashboard_app

    llamadas = []
    monkeypatch.setattr(dashboard_app.dashboard_service.api, "demo_riesgo",
                        lambda segundos: llamadas.append(segundos) or {"ok": True})
    response = dashboard_app.app.test_client().post("/demo-riesgo")
    assert response.status_code == 302
    assert llamadas == [15]
