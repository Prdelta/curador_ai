"""Cliente local para Ollama, sin APIs remotas ni dependencias OpenAI."""

from __future__ import annotations

import requests

from app.config import settings


class OllamaClient:
    """Cliente HTTP para la API nativa de chat local de Ollama."""

    def __init__(self, timeout: float = 180.0) -> None:
        self.base_url = settings.ollama_base_url.rstrip("/")
        self.url = f"{self.base_url}/api/chat"
        self.model = settings.ollama_model
        self.timeout = timeout

    def chat(self, messages: list[dict], temperature: float | None = None) -> str:
        """Envía un mensaje de chat y devuelve el contenido de texto."""
        temperatura = settings.ollama_temperature if temperature is None else temperature
        return self._chat(messages, temperature=temperatura)

    def chat_json(self, messages: list[dict]) -> str:
        """Chat forzando respuesta JSON (temperature=0)."""
        return self._chat(messages, temperature=0.0, format_json=True)

    def _chat(self, messages: list[dict], temperature: float, format_json: bool = False) -> str:
        body = {"model": self.model, "messages": messages, "stream": False,
                "think": False,
                "options": {"temperature": temperature, "num_ctx": settings.ollama_num_ctx,
                            "num_predict": 768}}
        if format_json:
            body["format"] = "json"
        response = requests.post(self.url, json=body, timeout=self.timeout)
        response.raise_for_status()
        return response.json().get("message", {}).get("content", "")

    def verificar(self) -> dict:
        """Comprueba los modelos disponibles en el endpoint local."""
        respuesta = requests.get(f"{self.base_url}/api/tags", timeout=10)
        respuesta.raise_for_status()
        return respuesta.json()
