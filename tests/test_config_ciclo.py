"""Valores por defecto de la configuración del ciclo y la demo."""

def test_valores_por_defecto_del_ciclo():
    from app.config import Settings

    s = Settings(_env_file=None)
    assert s.ciclo_intervalo_segundos == 10
    assert s.ciclo_habilitado is True
    assert s.demo_riesgo_segundos == 15
    assert s.demo_riesgo_temperatura_c == 40.0
    assert s.ciclo_llm_timeout_segundos == 20.0
    assert s.ciclo_llm_max_llamadas == 2
