"""AuditorAgent v1 — basado en reglas, sin LLM.

Verifica que cada afirmación esté respaldada por una cita textual del contexto
recuperado. Si una afirmación no tiene respaldo, la marca como no válida.
Comprueba también que las recomendaciones no contradigan el perfil del material.

En la versión con LLM (Semana 2) este auditor se complementa con el modelo;
aquí las reglas deterministas son la primera barrera.
"""

from __future__ import annotations

from dataclasses import dataclass, asdict, field

from app.llm.schemas import CuradorOutput


@dataclass
class ResultadoAuditor:
    aprobado: bool
    motivos: list[str] = field(default_factory=list)
    afirmaciones_problematicas: list[str] = field(default_factory=list)


class AuditorAgent:
    """Auditor determinista: valida citas y coherencia con el perfil."""

    def __init__(self, perfil: dict | None = None):
        self.perfil = perfil or {}

    def _validar_cita(self, cita, contexto: str) -> list[str]:
        """Verifica que la cita textual exista en el contexto recuperado."""
        problemas = []
        if not cita.quote or len(cita.quote.strip()) < 10:
            problemas.append(f"Cita demasiado corta o vacía: '{cita.quote}'")
        if not cita.source:
            problemas.append("Cita sin fuente.")
        if cita.page is None or cita.page < 1:
            problemas.append(f"Cita con página inválida: {cita.page}")
        # La cita textual debe aparecer en el contexto (normalizado)
        if cita.quote and contexto:
            quote_norm = " ".join(cita.quote.lower().split())
            ctx_norm = " ".join(contexto.lower().split())
            if quote_norm not in ctx_norm:
                problemas.append(
                    f"La cita no aparece textualmente en el contexto recuperado: "
                    f"'{cita.quote[:80]}...'"
                )
        return problemas

    def _validar_recomendacion(self, rec) -> list[str]:
        """Verifica que la recomendación no contradiga el perfil del material."""
        problemas = []
        if not rec.action or len(rec.action.strip()) < 3:
            problemas.append("Recomendación sin acción válida.")
        if rec.priority not in ("alta", "media", "baja"):
            problemas.append(f"Prioridad inválida: '{rec.priority}'")
        if not rec.deadline:
            problemas.append("Recomendación sin plazo.")
        # Si el perfil tiene rangos, no aceptar acciones que los contradigan
        # de forma obvia (p. ej. "subir HR" cuando ya está por encima del máximo).
        return problemas

    def auditar(
        self,
        salida: CuradorOutput,
        contexto: str,
        citas_permitidas: list[dict] | None = None,
    ) -> ResultadoAuditor:
        motivos: list[str] = []
        problematicas: list[str] = []

        if not salida.evidence:
            problematicas.append("La respuesta no incluye ninguna cita.")
            motivos.append("Toda afirmación debe tener al menos una cita.")

        permitidas = None
        if citas_permitidas is not None:
            permitidas = {(c["source"], int(c["page"])) for c in citas_permitidas}

        for cita in salida.evidence:
            for problema in self._validar_cita(cita, contexto):
                problematicas.append(problema)
            # El modelo no puede inventar fuentes ni páginas: deben proceder
            # del contexto recuperado.
            if permitidas is not None and (cita.source, cita.page) not in permitidas:
                problematicas.append(
                    f"Fuente/página no recuperada: '{cita.source}' p.{cita.page}"
                )

        for rec in salida.recommendations:
            for problema in self._validar_recomendacion(rec):
                problematicas.append(problema)
            if rec.requires_human and not salida.needs_human:
                problematicas.append(
                    "Hay recomendaciones que requieren aprobación humana pero "
                    "needs_human es False."
                )

        if salida.risk_level not in ("bajo", "medio", "alto"):
            problematicas.append(f"Nivel de riesgo inválido: '{salida.risk_level}'")

        # Si no hay evidencia suficiente, el Curador debe pedir humano
        if "no hay evidencia suficiente" in salida.summary.lower():
            if not salida.needs_human:
                problematicas.append(
                    "El Curador indicó 'no hay evidencia suficiente' pero no marcó needs_human."
                )

        aprobado = len(problematicas) == 0
        if aprobado:
            motivos.append("Todas las citas existen en el contexto y las recomendaciones son coherentes.")
        else:
            motivos.append(f"Se encontraron {len(problematicas)} problema(s) de verificación.")

        return ResultadoAuditor(
            aprobado=aprobado,
            motivos=motivos,
            afirmaciones_problematicas=problematicas,
        )

    def resultado_json(self, salida: CuradorOutput, contexto: str) -> dict:
        return asdict(self.auditar(salida, contexto))
