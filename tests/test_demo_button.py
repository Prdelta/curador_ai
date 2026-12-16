"""Prueba del botón de demostración en el panel."""

def test_boton_inyecta_15_segundos(monkeypatch):
    import sys
    from pathlib import Path
    # Asegurar que el path del proyecto curador_ai esté ANTES que el proyecto base
    project_root = Path(__file__).resolve().parent.parent
    sys.path.insert(0, str(project_root))
    # Eliminar cualquier dashboard.py del proyecto base del path
    base_dashboard = project_root.parent / "conservacion_esp32" / "dashboard.py"
    if base_dashboard.exists():
        # El módulo ya pudo haber sido importado; forzar reload
        import importlib
        if "dashboard" in sys.modules:
            del sys.modules["dashboard"]
        if "dashboard.app" in sys.modules:
            del sys.modules["dashboard.app"]
    
    import dashboard.app as dashboard_app

    llamadas = []
    monkeypatch.setattr(dashboard_app.dashboard_service.api, "demo_riesgo",
                        lambda segundos: llamadas.append(segundos) or {"ok": True})
    response = dashboard_app.app.test_client().post("/demo-riesgo")
    assert response.status_code == 302
    assert llamadas == [15]
