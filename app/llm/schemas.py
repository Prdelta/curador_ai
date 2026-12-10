"""Esquemas Pydantic del Curador (Contrato 5.1 del plan).

El Curador debe devolver siempre JSON válido según este esquema.
Si no hay evidencia suficiente: "no hay evidencia suficiente" y needs_human=True.
"""

from __future__ import annotations

from pydantic import BaseModel, Field, ConfigDict


class Evidence(BaseModel):
    model_config = ConfigDict(extra="forbid")
    source: str = Field(..., description="Fuente del documento, ej. ICOM-CC")
    page: int = Field(..., description="Número de página")
    quote: str = Field(..., description="Cita textual del contexto")


class Recommendation(BaseModel):
    model_config = ConfigDict(extra="forbid")
    action: str = Field(..., description="Acción recomendada, ej. ventilar")
    priority: str = Field(..., description="alta | media | baja")
    deadline: str = Field(..., description="Plazo, ej. hoy")
    requires_human: bool = Field(..., description="¿Requiere aprobación humana?")


class CuradorOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    risk_level: str = Field(..., description="bajo | medio | alto")
    summary: str = Field(..., description="Explicación breve en español")
    evidence: list[Evidence] = Field(..., description="Citas obligatorias")
    recommendations: list[Recommendation] = Field(
        ..., description="Recomendaciones priorizadas"
    )
    confidence: float = Field(..., ge=0.0, le=1.0, description="Confianza entre 0 y 1")
    needs_human: bool = Field(
        ..., description="True si requiere revisión o aprobación humana"
    )


class AuditorOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    aprobado: bool = Field(..., description="¿La respuesta pasa la auditoría?")
    motivos: list[str] = Field(..., description="Motivos de aprobación o rechazo")
    afirmaciones_problematicas: list[str] = Field(
        ..., description="Afirmaciones sin respaldo en el contexto"
    )


class Task(BaseModel):
    """Una tarea del plan. `tool` debe estar en la allowlist (Sección 5.2)."""

    model_config = ConfigDict(extra="forbid")
    id: str = Field(..., description="Identificador de la tarea, p. ej. T3")
    tool: str = Field(..., description="Nombre de la herramienta allowlist")
    params: dict = Field(default_factory=dict, description="Parámetros de la herramienta")
    reason: str = Field(..., description="Por qué se propone esta tarea")
    requires_approval: bool = Field(
        False, description="True solo para acciones físicas (control_actuator)"
    )


class Plan(BaseModel):
    """Plan de acción del PlannerAgent (Sección 3.3, flujo de acción física)."""

    model_config = ConfigDict(extra="forbid")
    trace_id: str = Field(..., description="Trazabilidad del ciclo que originó el plan")
    objetivo: str = Field(..., description="Objetivo en lenguaje natural")
    tareas: list[Task] = Field(..., description="Tareas ordenadas, solo allowlist")
