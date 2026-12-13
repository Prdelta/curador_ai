"""Experimento comparativo: cadena secuencial vs deliberación (Sección 6.7).

Ejecutable sin llama-server mediante dobles de prueba inyectados.
Mide coordinación entre agentes, no correctitud documental real.
"""

from __future__ import annotations

import json
import statistics
import time
from pathlib import Path
from types import SimpleNamespace

from app.orchestrator.machine import OrquestadorDeliberacion

_CAMPOS_REQUERIDOS = {
    "id", "material", "riesgo_analyst", "motivo_analyst",
    "curator_rondas", "esperado",
}
_ESPERADOS_VALIDOS = {"decision_r1", "decision_r2", "escalamiento"}


class _ResultadoAnalistaSintetico:
    """Doble de ResultadoAnalista inyectado desde el escenario."""

    def __init__(self, escenario: dict):
        self.riesgo = escenario["riesgo_analyst"]
        self.motivo_riesgo = escenario["motivo_analyst"]
        self.entrenado = True
        self.advertencias = []
        self.temperatura = 12.0
        self.humedad = 32.0
        self.origen_utc = "2026-12-10T00:00:00+00:00"
        self.objetivo_utc = "2026-12-10T00:30:00+00:00"
        self.trace_id = escenario["id"]
        self.material = escenario["material"]


class _CuradorFalsoEscenario:
    """Doble de CuratorAgent que consume curator_rondas en orden."""

    def __init__(self, rondas: list[dict]):
        self.rondas = list(rondas)
        self.llamadas = 0
        self._client = SimpleNamespace(llamadas=0)

    def consultar(self, pregunta: str, datos_sensor: dict | None = None):
        self.llamadas += 1
        self._client.llamadas = self.llamadas
        if not self.rondas:
            raise AssertionError(
                "Escenario sin respuesta mock para la ronda solicitada"
            )
        datos = self.rondas.pop(0)
        salida = SimpleNamespace(**datos["salida"])
        return SimpleNamespace(
            ruta=datos["ruta"],
            aprobado=datos["aprobado"],
            salida=salida,
            citas=list(datos.get("citas", [])),
            trace_id=datos.get("trace_id", "t1"),
        )


def cargar_escenarios(path: Path) -> list[dict]:
    """Carga y valida un archivo JSONL de escenarios de conflicto."""
    path = Path(path)
    if not path.exists():
        raise FileNotFoundError(f"No existe el archivo de escenarios: {path}")
    escenarios = []
    with path.open(encoding="utf-8") as f:
        for numero, linea in enumerate(f, start=1):
            linea = linea.strip()
            if not linea:
                continue
            try:
                escenario = json.loads(linea)
            except json.JSONDecodeError as exc:
                raise ValueError(
                    f"Línea {numero}: JSON inválido: {exc}"
                ) from exc
            faltantes = _CAMPOS_REQUERIDOS - set(escenario)
            if faltantes:
                raise ValueError(
                    f"Línea {numero}: campos faltantes {sorted(faltantes)}"
                )
            if escenario["esperado"] not in _ESPERADOS_VALIDOS:
                raise ValueError(
                    f"Línea {numero}: esperado inválido '{escenario['esperado']}'"
                )
            escenarios.append(escenario)
    if not escenarios:
        raise ValueError("El archivo no contiene escenarios")
    return escenarios


def _veredicto_cadena(riesgo_analyst: str, curador_primero: dict) -> str:
    """Modo cadena: sin deliberación, el veredicto viene del riesgo del Analyst."""
    if riesgo_analyst != "alto":
        return "decision"
    if curador_primero.get("ruta") == "llm" and curador_primero.get("aprobado"):
        return "decision"
    return "escalamiento"


def ejecutar_experimento(
    escenarios: list[dict], modo: str, db_path: Path
) -> dict:
    """Ejecuta el experimento en modo 'cadena' o 'deliberacion'."""
    if modo not in ("cadena", "deliberacion"):
        raise ValueError(f"Modo desconocido: {modo}")

    detalles = []
    latencias_ms = []
    total_llm = 0
    conflictos_iniciales = 0
    conflictos_detectados = 0
    escalamientos_falsos = 0

    for escenario in escenarios:
        inicio = time.perf_counter()

        if modo == "cadena":
            # Línea base actual: Analyst da riesgo, Curator responde una vez.
            curador_primero = escenario["curator_rondas"][0]
            veredicto = _veredicto_cadena(
                escenario["riesgo_analyst"], curador_primero
            )
            consultas_curador = 1
            llm = None
        else:
            # Deliberación completa (Fase 4).
            curador_falso = _CuradorFalsoEscenario(
                escenario["curator_rondas"]
            )

            def factory(c=curador_falso):
                return c

            orquestador = OrquestadorDeliberacion(
                material=escenario["material"],
                curator_factory=factory,
                db_path=str(db_path),
            )
            analista = _ResultadoAnalistaSintetico(escenario)
            resultado = orquestador.evaluar(analista)
            if resultado is None:
                # Riesgo no alto: sin deliberación, veredicto por defecto
                veredicto = "decision"
                consultas_curador = 0
                llm = 0
            else:
                veredicto = resultado.veredicto
                consultas_curador = curador_falso.llamadas
                llm = curador_falso._client.llamadas
                total_llm += llm or 0

        fin = time.perf_counter()
        latencias_ms.append((fin - inicio) * 1000)

        # Clasificación para métricas de conflicto
        riesgo_alto = escenario["riesgo_analyst"] == "alto"
        curador_disente = (
            modo == "deliberacion"
            and len(escenario["curator_rondas"]) > 1
        ) or (
            modo == "cadena"
            and escenario["curator_rondas"][0].get("salida", {}).get("risk_level")
            not in (escenario["riesgo_analyst"],)
        )
        if riesgo_alto:
            conflictos_iniciales += 1
            if veredicto in ("decision", "escalamiento_humano"):
                conflictos_detectados += 1

        if veredicto == "escalamiento_humano" and escenario["esperado"].startswith("decision"):
            escalamientos_falsos += 1

        detalles.append({
            "id": escenario["id"],
            "material": escenario["material"],
            "riesgo_analyst": escenario["riesgo_analyst"],
            "esperado": escenario["esperado"],
            "veredicto": veredicto,
            "consultas_curador": consultas_curador,
            "llm_invocaciones": llm,
            "latencia_ms": round((fin - inicio) * 1000, 2),
        })

    recall = (
        conflictos_detectados / conflictos_iniciales
        if conflictos_iniciales > 0 else 0.0
    )

    def _percentil(valores, p):
        if not valores:
            return 0.0
        ordenados = sorted(valores)
        k = (len(ordenados) - 1) * (p / 100)
        f = int(k)
        c = f + 1
        if c >= len(ordenados):
            return ordenados[f]
        d = k - f
        return ordenados[f] + (ordenados[c] - ordenados[f]) * d

    return {
        "cliente": "mock",
        "modo": modo,
        "items": len(escenarios),
        "metricas": {
            "recall_conflicto": round(recall, 4),
            "escalamientos_falsos": escalamientos_falsos,
            "invocaciones_llm": total_llm,
            "latencia_no_llm_ms_p50": round(_percentil(latencias_ms, 50), 2),
            "latencia_no_llm_ms_p95": round(_percentil(latencias_ms, 95), 2),
        },
        "detalles": detalles,
    }
