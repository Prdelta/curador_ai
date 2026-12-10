"""Cliente OpenAI-compatible para llama-server (modelo único del plan).

Configuración obligatoria (Sección 1.4 del plan):
- temperature = 0 (determinista)
- num_ctx = 4096
- -np 1 (un solo slot paralelo)
- -ngl 99 (usa la GPU disponible)
- API en http://127.0.0.1:8080/v1

Se usa `requests` en lugar del paquete `openai`: en este equipo Windows bloquea
la DLL de `jiter` (dependencia de openai) mediante Control de aplicaciones. El
endpoint de llama-server es OpenAI-compatible, así que un POST JSON directo
tiene exactamente el mismo efecto sin dependencias nativas.
"""

from __future__ import annotations

import requests

from app.config import settings


class LlamaClient:
    """Envoltura mínima sobre la API chat de llama-server."""

    def __init__(self, timeout: float = 180.0) -> None:
        self.base_url = settings.llama_base_url.rstrip("/")
        self.url = f"{self.base_url}/chat/completions"
        self.model = settings.llama_model
        self.timeout = timeout

    def chat(self, messages: list[dict], temperature: float | None = None) -> str:
        """Envía un mensaje de chat y devuelve el contenido de texto."""
        temperatura = settings.llama_temperature if temperature is None else temperature
        respuesta = requests.post(
            self.url,
            json={
                "model": self.model,
                "messages": messages,
                "temperature": temperatura,
                "stream": False,
            },
            timeout=self.timeout,
        )
        respuesta.raise_for_status()
        datos = respuesta.json()
        return datos["choices"][0]["message"]["content"] or ""

    def chat_json(self, messages: list[dict]) -> str:
        """Chat forzando respuesta JSON (temperature=0)."""
        return self.chat(messages, temperature=0.0)

    def verificar(self) -> dict:
        """Comprueba que el servidor responde en `/v1/models`."""
        respuesta = requests.get(f"{self.base_url}/models", timeout=10)
        respuesta.raise_for_status()
        return respuesta.json()
