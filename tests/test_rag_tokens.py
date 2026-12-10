"""Pruebas de la tokenización en español del retriever."""

from __future__ import annotations

from app.rag.retriever import _tokens


def test_tokens_quita_acentos_y_puntuacion():
    assert _tokens("¿Fotografía, ¿iluminación?") == ["fotografia", "iluminacion"]


def test_tokens_quita_palabras_vacias():
    tokens = _tokens("El nivel de iluminación para fotografia no debe superar los 50 lux")
    assert "el" not in tokens
    assert "de" not in tokens
    assert "para" not in tokens
    # "no" se conserva: la negación cambia el sentido en conservación
    assert "no" in tokens
    assert "lux" in tokens
    assert "50" in tokens


def test_tokens_unifica_plural():
    # "fotografías" y "fotografía" deben coincidir
    assert _tokens("fotografías") == _tokens("fotografía")
    # "materiales" -> "material"
    assert _tokens("materiales") == ["material"]


def test_tokens_numeros_se_conservan():
    # "entre" y "y" son palabras vacías; los números y la unidad se conservan
    assert _tokens("entre 18 y 24 °C") == ["18", "24", "c"]
