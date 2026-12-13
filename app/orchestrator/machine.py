"""Máquina de estados de deliberación (Opción A del plan).

Dispara solo cuando el Analyst reporta riesgo alto. El Auditor compara
las posiciones de Analyst y Curator; ante conflicto lanza una segunda
ronda con evidencia dirigida; si persiste, escala al humano.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable

from app.config import settings
from app.db import (
    leer_deliberaciones,
    registrar_deliberacion,
)
from app.orchestrator.adapters import (
    construir_pregunta,
    posicion_analyst,
    posicion_curator,
)
from app.orchestrator.auditor_deliberacion import AuditorDeliberacion
from app.orchestrator.posicion import Posicion


@dataclass
class ResultadoDeliberacion:
    trace_id: str
    riesgo_final: str
    veredicto: str            # "decision" | "escalamiento_humano"
    needs_human: bool
    rondas: int
    posiciones: list[Posicion] = field(default_factory=list)
    motivos: list[str] = field(default_factory=list)
    llm_invocaciones: int | None = None

    def to_dict(self) -> dict:
        return {
            "trace_id": self.trace_id,
            "riesgo_final": self.riesgo_final,
            "veredicto": self.veredicto,
            "needs_human": self.needs_human,
            "rondas": self.rondas,
            "posiciones": [p.to_dict() for p in self.posiciones],
            "motivos": self.motivos,
            "llm_invocaciones": self.llm_invocaciones,
        }


def _contar_llm(curador) -> int | None:
    cliente = getattr(curador, "_client", None)
    if cliente is None:
        return None
    return getattr(cliente, "llamadas", None)


class OrquestadorDeliberacion:
    def __init__(
        self,
        material: str = "papel",
        curator_factory: Callable[[], object] | None = None,
        db_path: str | None = None,
        auditor: AuditorDeliberacion | None = None,
    ):
        from pathlib import Path

        self.material = material
        self.db_path = Path(db_path) if db_path else None
        self._curator_factory = curator_factory or self._curador_por_defecto
        self.auditor = auditor or AuditorDeliberacion()

    # ------------------------------------------------------------------ defecto

    def _curador_por_defecto(self):
        from app.rag.embeddings import Embedder
        from app.rag.retriever import Retriever
        from app.rag.store import VectorStore
        from app.agents.curator import CuratorAgent

        store = VectorStore(settings.vectorstore_dir)
        embedder = Embedder(settings.embedding_model)
        retriever = Retriever(store, embedder)
        return CuratorAgent(retriever, material=self.material)

    # ---------------------------------------------------------------- deliberar

    def evaluar(
        self,
        analista,
        advertencias_sensor: list[str] | None = None,
    ) -> ResultadoDeliberacion | None:
        """Devuelve None salvo que el Analyst reporte riesgo alto."""
        if analista.riesgo != "alto":
            return None

        trace_id = analista.trace_id
        posiciones: list[Posicion] = []
        motivos: list[str] = []
        rondas = 0
        llm_invocaciones: list[int] = []

        # -------------------------------- ronda 1: pregunta normal -------------
        pos_analyst = posicion_analyst(
            analista, advertencias_sensor, ronda=1
        )
        posiciones.append(pos_analyst)
        self._persistir(trace_id, 1, "analyst", pos_analyst, "inicio")

        curador = self._curator_factory()
        pregunta = construir_pregunta(
            self.material, analista.motivo_riesgo, contraejemplo=False
        )
        salida_curador = curador.consultar(pregunta)
        llm_invocaciones.append(_contar_llm(curador))

        pos_curator = posicion_curator(salida_curador, ronda=1)
        self._persistir(
            trace_id, 1, "curator", pos_curator, "consulta_1"
        )
        if pos_curator is not None:
            posiciones.append(pos_curator)

        revision = self.auditor.auditar(pos_analyst, pos_curator)
        motivos.extend(revision.motivos)

        if not revision.conflicto:
            rondas = 1
            return self._final(
                trace_id=trace_id,
                riesgo_final=pos_curator.riesgo if pos_curator else "alto",
                veredicto="decision",
                needs_human=False,
                rondas=rondas,
                posiciones=posiciones,
                motivos=motivos,
                llm_invocaciones=llm_invocaciones[0] if llm_invocaciones else None,
            )

        # -------------------------------- ronda 2: contraejemplo --------------
        # Nueva instancia del curador: cada ronda es una consulta independiente
        # con evidencia dirigida (contra-ejemplo).
        curador2 = self._curator_factory()
        pregunta2 = construir_pregunta(
            self.material, analista.motivo_riesgo, contraejemplo=True
        )
        salida2 = curador2.consultar(pregunta2)
        llm_invocaciones.append(_contar_llm(curador2))

        pos_curator2 = posicion_curator(salida2, ronda=2)
        self._persistir(trace_id, 2, "curator", pos_curator2, "consulta_2")
        if pos_curator2 is not None:
            posiciones.append(pos_curator2)

        revision2 = self.auditor.auditar(pos_analyst, pos_curator2)
        motivos.extend(revision2.motivos)
        rondas = 2

        if revision2.conflicto:
            # Persistencia obligada aunque falle
            self._persistir(trace_id, 2, "auditor", None, "conflicto")
            return self._final(
                trace_id=trace_id,
                riesgo_final="alto",
                veredicto="escalamiento_humano",
                needs_human=True,
                rondas=rondas,
                posiciones=posiciones,
                motivos=motivos,
                llm_invocaciones=llm_invocaciones[-1] if llm_invocaciones else None,
            )

        # Convergencia en ronda 2
        riesgo_final = (
            pos_curator2.riesgo if pos_curator2 else pos_analyst.riesgo
        )
        return self._final(
            trace_id=trace_id,
            riesgo_final=riesgo_final,
            veredicto="decision",
            needs_human=False,
            rondas=rondas,
            posiciones=posiciones,
            motivos=motivos,
            llm_invocaciones=llm_invocaciones[-1] if llm_invocaciones else None,
        )

    # ---------------------------------------------------------------- persistencia

    def _persistir(self, trace_id, ronda, agente, posicion, veredicto):
        if self.db_path is None:
            return
        try:
            registrar_deliberacion(
                trace_id, ronda, agente,
                posicion.to_dict() if isinstance(posicion, Posicion) else None,
                veredicto,
                path=self.db_path,
            )
        except FileNotFoundError:
            # Sin base: la deliberación sigue en memoria, no se detiene
            pass

    def _final(self, **kwargs) -> ResultadoDeliberacion:
        resultado = ResultadoDeliberacion(**kwargs)
        self._persistir(
            resultado.trace_id, resultado.rondas, "auditor", None,
            "final:" + resultado.veredicto,
        )
        return resultado
