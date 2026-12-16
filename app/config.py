"""Configuración centralizada de CuradorAI.

Lee variables de entorno del archivo `.env` con valores por defecto alineados
al plan del proyecto (CuradorAI_PLAN.md).
"""

from __future__ import annotations

from pathlib import Path
from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

BASE_DIR = Path(__file__).resolve().parent.parent


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8")

    # --- LLM local: Ollama es el único proveedor de inferencia ---
    ollama_base_url: str = Field("http://127.0.0.1:11434")
    ollama_model: str = Field("qwen3.5:4b")
    ollama_temperature: float = Field(0.0)
    ollama_num_ctx: int = Field(4096)

    # --- Embeddings (CPU) ---
    # Repo completo: "multilingual-e5-small" a secas resuelve a
    # sentence-transformers/multilingual-e5-small (no existe) y fuerza el fallback.
    embedding_model: str = Field("intfloat/multilingual-e5-small")

    # --- Rutas ---
    data_dir: Path = Field(BASE_DIR / "data")
    documents_dir: Path = Field(BASE_DIR / "data" / "documents")
    profiles_dir: Path = Field(BASE_DIR / "data" / "profiles")
    vectorstore_dir: Path = Field(BASE_DIR / "data" / "vectorstore")
    golden_set_dir: Path = Field(BASE_DIR / "data" / "golden_set")
    reports_dir: Path = Field(BASE_DIR / "data" / "reports")

    # --- Notificaciones (opcional; sin token no se hace ninguna llamada de red) ---
    telegram_bot_token: str = Field("")
    telegram_chat_id: str = Field("")

    # --- Proyecto base (conservacion_esp32) ---
    base_project_dir: Path = Field(BASE_DIR / ".." / "conservacion_esp32")
    base_db_path: Path = Field(BASE_DIR / ".." / "conservacion_esp32" / "data" / "mediciones.sqlite3")

    # --- API ---
    api_host: str = Field("127.0.0.1")
    api_port: int = Field(8700)

    # --- RAG ---
    chunk_size_tokens: int = Field(600)
    chunk_overlap_tokens: int = Field(100)
    top_k: int = Field(5)

    # --- Ciclo automático y demo ---
    ciclo_intervalo_segundos: int = Field(10)
    ciclo_habilitado: bool = Field(True)
    demo_riesgo_segundos: int = Field(15)
    demo_riesgo_temperatura_c: float = Field(40.0)
    ciclo_llm_timeout_segundos: float = Field(20.0)
    ciclo_llm_max_llamadas: int = Field(2)

    # --- Perfiles de material ---
    material_profiles: dict = Field(
        {
            "papel": {
                "temperature_c": {"min": 18, "max": 24, "source": "ICOM-CC"},
                "humidity_pct": {"min": 40, "max": 60, "source": "ICOM-CC"},
                "light": {"max": 50, "unit": "lux", "source": "ISO 11799"},
                "notes": "Evitar fluctuaciones bruscas de HR.",
            },
            "textil": {
                "temperature_c": {"min": 18, "max": 24, "source": "ICOM-CC"},
                "humidity_pct": {"min": 45, "max": 55, "source": "ICOM-CC"},
                "light": {"max": 50, "unit": "lux", "source": "ISO 11799"},
                "notes": "Fibras naturales sensibles a la luz y la humedad.",
            },
            "madera": {
                "temperature_c": {"min": 18, "max": 24, "source": "ICOM-CC"},
                "humidity_pct": {"min": 40, "max": 60, "source": "ICOM-CC"},
                "light": {"max": 200, "unit": "lux", "source": "ISO 11799"},
                "notes": "Evitar cambios bruscos de humedad relativa.",
            },
            "metal": {
                "temperature_c": {"min": 18, "max": 24, "source": "ICOM-CC"},
                "humidity_pct": {"min": 35, "max": 55, "source": "ICOM-CC"},
                "light": {"max": 300, "unit": "lux", "source": "ISO 11799"},
                "notes": "Controlar HR para evitar corrosión.",
            },
            "fotografia": {
                "temperature_c": {"min": 18, "max": 22, "source": "ICOM-CC"},
                "humidity_pct": {"min": 30, "max": 40, "source": "ICOM-CC"},
                "light": {"max": 50, "unit": "lux", "source": "ISO 11799"},
                "notes": "Baja humedad y poca luz para emulsiones.",
            },
            "pergamino": {
                "temperature_c": {"min": 18, "max": 24, "source": "ICOM-CC"},
                "humidity_pct": {"min": 40, "max": 60, "source": "ICOM-CC"},
                "light": {"max": 50, "unit": "lux", "source": "ISO 11799"},
                "notes": "Higroscópico; evitar fluctuaciones de HR.",
            },
            "cuero": {
                "temperature_c": {"min": 18, "max": 24, "source": "ICOM-CC"},
                "humidity_pct": {"min": 40, "max": 60, "source": "ICOM-CC"},
                "light": {"max": 50, "unit": "lux", "source": "ISO 11799"},
                "notes": "Evitar secado y agrietamiento.",
            },
        }
    )

    # --- Tablas nuevas (no modificar measurements del proyecto base) ---
    # events, agent_runs, reports, approvals se crean en la misma base SQLite.


settings = Settings()
