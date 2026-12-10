"""CuratorAgent — respuesta con RAG estricto y citas (Semana 2 del plan).

Flujo (Sección 3.3 / 4.2):

    pregunta -> Retriever -> ¿recuperación fuerte?
                                no -> negativa determinista (sin LLM, sin citas)
                                sí -> prompt con contexto citado -> LLM -> JSON
                                      -> AuditorAgent -> (1 reintento si falla)
                                      -> si sigue fallando: negativa

La negativa es determinista y **no llama al LLM**: cuando no hay evidencia,
el modelo no intervene. Así se cumple la regla del plan de no inventar fuentes,
páginas ni cifras (Sección 1.3 y 5.1).

El cliente LLM se inyecta para poder probar el agente sin llama-server; en
producción se usa `LlamaClient` (OpenAI-compatible, temperature=0).
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Callable

from app.agents.auditor import AuditorAgent
from app.config import settings
from app.llm.schemas import CuradorOutput
from app.rag.citations import construir_citas
from app.rag.retriever import Retriever

NEGATIVA = "no hay evidencia suficiente"

SISTEMA = """Eres un curador de conservación preventiva. Respondes solo con la
evidencia recuperada. Si no hay evidencia suficiente, dilo y pide revisión
humana. Nunca inventes fuentes, páginas ni cifras. Devuelve JSON válido según
el esquema. Cita siempre fuente y página. Distingue medición de estimación.

Reglas obligatorias:
- Cada `evidence.quote` debe copiarse literalmente del CONTEXTO RECUPERADO.
- Cada `evidence.source` y `evidence.page` deben ser los del bloque citado.
- No puedes citar datos del sensor como fuente documental: son medición, no
  documento. Úsalos solo para contextualizar el riesgo.
- `risk_level` es bajo | medio | alto; `priority` es alta | media | baja.
- `confidence` está entre 0 y 1.
- Si una recomendación requiere aprobación humana, `needs_human` debe ser true.

Devuelve ÚNICAMENTE un objeto JSON con esta forma:
{
  "risk_level": "medio",
  "summary": "Explicación breve en español",
  "evidence": [{"source": "ICOM-CC", "page": 12, "quote": "..."}],
  "recommendations": [
    {"action": "ventilar", "priority": "alta", "deadline": "hoy",
     "requires_human": true}
  ],
  "confidence": 0.82,
  "needs_human": true
}
"""


@dataclass
class ResultadoCurador:
    salida: CuradorOutput
    aprobado: bool
    motivos_auditoria: list[str] = field(default_factory=list)
    ruta: str = ""                     # negativa | llm | rechazado | sin_servidor | invalido
    citas: list[dict] = field(default_factory=list)
    error: str | None = None

    def to_dict(self) -> dict:
        return {
            "salida": self.salida.model_dump(),
            "aprobado": self.aprobado,
            "motivos_auditoria": self.motivos_auditoria,
            "ruta": self.ruta,
            "citas": self.citas,
            "error": self.error,
        }


class CuratorAgent:
    def __init__(
        self,
        retriever: Retriever,
        material: str = "papel",
        client=None,
        auditor: AuditorAgent | None = None,
        max_intentos: int = 2,
    ):
        self.retriever = retriever
        self.material = material
        self.perfil = settings.material_profiles.get(material, {})
        self._client = client
        self.auditor = auditor or AuditorAgent(self.perfil)
        self.max_intentos = max(1, max_intentos)

    # ------------------------------------------------------------------ LLM
    def _llm(self, mensajes: list[dict]) -> str:
        """Llama al cliente inyectado o, por defecto, a llama-server."""
        if self._client is None:
            from app.llm.client import LlamaClient

            self._client = LlamaClient()
        if callable(self._client) and not hasattr(self._client, "chat_json"):
            return self._client(mensajes)
        return self._client.chat_json(mensajes)

    # -------------------------------------------------------------- prompt
    @staticmethod
    def _formatear_contexto(citas: list) -> str:
        bloques = []
        for i, cita in enumerate(citas, start=1):
            c = cita.to_dict() if hasattr(cita, "to_dict") else dict(cita)
            bloques.append(
                f"[{i}] Fuente: {c['source']} | Página: {c['page']}\n{c['quote']}"
            )
        return "\n\n".join(bloques)

    def _mensajes(
        self, pregunta: str, contexto: str, datos_sensor: dict | None
    ) -> list[dict]:
        partes = [
            f"PREGUNTA: {pregunta}",
            f"PERFIL DEL MATERIAL ({self.material}): "
            + json.dumps(self.perfil, ensure_ascii=False),
        ]
        if datos_sensor:
            partes.append(
                "DATOS DE MEDICIÓN / ESTIMACIÓN (no citables como fuente documental):\n"
                + json.dumps(datos_sensor, ensure_ascii=False, default=str)
            )
        partes.append(
            "CONTEXTO RECUPERADO (solo puedes citar estos bloques; copia la cita "
            "literalmente):\n" + (contexto or "(vacío)")
        )
        return [
            {"role": "system", "content": SISTEMA},
            {"role": "user", "content": "\n\n".join(partes)},
        ]

    # ------------------------------------------------------------ salidas
    @staticmethod
    def _salida_negativa(motivo: str = "") -> CuradorOutput:
        summary = NEGATIVA
        if motivo:
            summary = f"{NEGATIVA}: {motivo}."
        return CuradorOutput(
            risk_level="medio",
            summary=summary,
            evidence=[],
            recommendations=[],
            confidence=0.0,
            needs_human=True,
        )

    def _negativa(self, motivo: str, citas: list[dict], ruta: str, error: str | None = None) -> ResultadoCurador:
        return ResultadoCurador(
            salida=self._salida_negativa(motivo),
            aprobado=True,  # la negativa es la respuesta correcta por diseño
            motivos_auditoria=[
                "Respuesta determinista: sin evidencia suficiente, no se emiten citas."
            ],
            ruta=ruta,
            citas=citas,
            error=error,
        )

    @staticmethod
    def _parsear(texto: str) -> CuradorOutput | None:
        """Extrae el primer objeto JSON del texto y lo valida contra el esquema."""
        if not texto:
            return None
        limpio = texto.strip()
        if limpio.startswith("```"):
            limpio = limpio.split("```", 2)[1]
            if limpio.lstrip().startswith("json"):
                limpio = limpio.lstrip()[4:]
        inicio, fin = limpio.find("{"), limpio.rfind("}")
        if inicio < 0 or fin <= inicio:
            return None
        try:
            datos = json.loads(limpio[inicio : fin + 1])
            return CuradorOutput.model_validate(datos)
        except Exception:  # noqa: BLE001 — JSON inválido se trata como fallo
            return None

    # ------------------------------------------------------------- flujo
    def consultar(
        self, pregunta: str, datos_sensor: dict | None = None
    ) -> ResultadoCurador:
        resultados = self.retriever.buscar(pregunta, top_k=settings.top_k)

        # Camino de negativa: no hay evidencia -> no se llama al LLM
        if not self.retriever.recuperacion_fuerte(resultados):
            return self._negativa(
                "el contexto recuperado no respalda una respuesta",
                citas=[],
                ruta="negativa",
            )

        citas = construir_citas(
            resultados, pregunta, minimo_score=self.retriever.umbral_fuerza
        )
        if not citas:
            return self._negativa(
                "las fuentes recuperadas no aportan citas válidas",
                citas=[],
                ruta="negativa",
            )

        contexto = self._formatear_contexto(citas)
        citas_dict = [c.to_dict() for c in citas]
        mensajes = self._mensajes(pregunta, contexto, datos_sensor)

        salida: CuradorOutput | None = None
        auditoria = None
        for intento in range(self.max_intentos):
            try:
                texto = self._llm(mensajes)
            except Exception as exc:  # llama-server apagado, timeout, etc.
                return self._negativa(
                    "el modelo no está disponible",
                    citas=citas_dict,
                    ruta="sin_servidor",
                    error=f"{type(exc).__name__}: {exc}",
                )

            salida = self._parsear(texto)
            if salida is None:
                if intento + 1 < self.max_intentos:
                    mensajes.append({
                        "role": "user",
                        "content": "La respuesta no era un JSON válido. Devuelve solo el objeto JSON del esquema.",
                    })
                    continue
                return self._negativa(
                    "el modelo devolvió una salida inválida",
                    citas=citas_dict,
                    ruta="invalido",
                    error=str(texto)[:300],
                )

            auditoria = self.auditor.auditar(salida, contexto, citas_permitidas=citas_dict)
            if auditoria.aprobado:
                return ResultadoCurador(
                    salida=salida,
                    aprobado=True,
                    motivos_auditoria=auditoria.motivos,
                    ruta="llm",
                    citas=citas_dict,
                )

            if intento + 1 < self.max_intentos:
                mensajes.append({
                    "role": "user",
                    "content": (
                        "La auditoría rechazó tu salida por: "
                        + "; ".join(auditoria.afirmaciones_problematicas)
                        + ". Corrígela y devuelve solo el JSON válido, citando "
                        "literalmente el contexto recuperado."
                    ),
                })

        # Agotados los intentos: no se devuelve una respuesta no verificada
        motivos = auditoria.motivos if auditoria else []
        if auditoria:
            motivos = motivos + auditoria.afirmaciones_problematicas
        return ResultadoCurador(
            salida=self._salida_negativa("la salida del modelo no superó la auditoría"),
            aprobado=False,
            motivos_auditoria=motivos,
            ruta="rechazado",
            citas=citas_dict,
        )
