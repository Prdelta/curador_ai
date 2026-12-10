"""PlannerAgent — convierte una alerta en un plan de tareas allowlist.

El plan es determinista: no depende del LLM (el modelo no controla el tiempo
real, decisión D1). Sólo traduce el nivel de riesgo y las recomendaciones ya
auditadas del Curador en tareas de la Sección 5.2. Cualquier herramienta fuera
de la allowlist se descarta antes de devolver el plan.

Las acciones físicas (`control_actuator`) se marcan con `requires_approval=True`;
el ExecutorAgent no las ejecutará sin aprobación humana en `approvals`.
"""

from __future__ import annotations

import uuid

from app.llm.schemas import CuradorOutput, Plan, Task
from app.tools.registry import permitida


class PlannerAgent:
    def __init__(self, material: str = "papel"):
        self.material = material

    def planificar(
        self,
        riesgo: str,
        motivo: str = "",
        salida: CuradorOutput | None = None,
        trace_id: str | None = None,
    ) -> Plan:
        trace_id = trace_id or str(uuid.uuid4())
        tareas: list[Task] = []

        def añadir(tool: str, reason: str, params: dict | None = None,
                   requires_approval: bool = False) -> None:
            if not permitida(tool):
                return  # defensa en profundidad: nunca sale del allowlist
            tareas.append(Task(
                id=f"T{len(tareas) + 1}",
                tool=tool,
                params=params or {},
                reason=reason,
                requires_approval=requires_approval,
            ))

        # 1. Recopilación de contexto (bajo riesgo, siempre)
        añadir("read_sensor_window", "Confirmar la ventana de mediciones actual.")
        añadir("get_forecast", "Obtener la estimación a 30 minutos.",
               {"material": self.material})
        pregunta = salida.summary if salida else motivo
        añadir("search_docs", "Buscar respaldo documental para la alerta.",
               {"pregunta": pregunta or f"riesgo {riesgo} para {self.material}"})
        añadir("get_material_profile", "Recuperar los rangos seguros del material.",
               {"material": self.material})

        # 2. Acciones de respuesta según riesgo
        if riesgo in ("medio", "alto"):
            añadir("send_telegram", "Notificar la alerta al usuario piloto.",
                   {"mensaje": f"Alerta de conservación ({riesgo}): {motivo or pregunta}"})
        if riesgo == "alto":
            añadir("create_report", "Documentar el incidente para el informe diario.",
                   {"contenido": f"# Incidente\n\nRiesgo: {riesgo}\nMotivo: {motivo}\n"})
            añadir("schedule_task", "Programar revisión de seguimiento.",
                   {"tarea": f"Revisar condiciones de {self.material}"})

        # 3. Recomendaciones del Curador que exigen aprobación humana
        if salida:
            for rec in salida.recommendations:
                if rec.requires_human:
                    añadir(
                        "control_actuator",
                        f"Acción propuesta por el Curador: {rec.action}",
                        {"accion": rec.action, "prioridad": rec.priority,
                         "plazo": rec.deadline},
                        requires_approval=True,
                    )

        # 4. Publicar estado final
        añadir("update_dashboard", "Publicar el estado en el panel.",
               {"estado": {"riesgo": riesgo, "motivo": motivo, "material": self.material}})

        return Plan(
            trace_id=trace_id,
            objetivo=f"Evaluar y mitigar riesgo {riesgo} para {self.material}",
            tareas=tareas,
        )
