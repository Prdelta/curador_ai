"""Pruebas del cliente Ollama sin servidor (requests simulado)."""

from __future__ import annotations

from app.llm.client import OllamaClient


class _Respuesta:
    def __init__(self, datos: dict):
        self._datos = datos

    def raise_for_status(self) -> None:
        return None

    def json(self) -> dict:
        return self._datos


def test_chat_json_envia_temperature_cero(monkeypatch):
    capturado: dict = {}

    def fake_post(url, json=None, timeout=None):
        capturado.update(url=url, json=json, timeout=timeout)
        return _Respuesta({"message": {"content": '{"ok": true}'}})

    monkeypatch.setattr("app.llm.client.requests.post", fake_post)
    cliente = OllamaClient(timeout=7)
    salida = cliente.chat_json([{"role": "user", "content": "hola"}])

    assert salida == '{"ok": true}'
    assert capturado["url"].endswith("/api/chat")
    assert capturado["json"]["options"]["temperature"] == 0.0
    assert capturado["json"]["format"] == "json"
    assert capturado["json"]["think"] is False
    assert capturado["json"]["stream"] is False
    assert capturado["timeout"] == 7


def test_verificar_modelos(monkeypatch):
    capturado: dict = {}

    def fake_get(url, timeout=None):
        capturado["url"] = url
        return _Respuesta({"models": [{"name": "qwen3.5:4b"}]})

    monkeypatch.setattr("app.llm.client.requests.get", fake_get)
    cliente = OllamaClient()
    assert cliente.verificar() == {"models": [{"name": "qwen3.5:4b"}]}
    assert capturado["url"].endswith("/api/tags")
