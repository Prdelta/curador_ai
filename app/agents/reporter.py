"""ReporterAgent v1 — informe diario determinista a partir de eventos.

No usa el LLM: agrupa eventos reales de `events` y produce Markdown verificable.
La versión futura con LLM podrá redactar el resumen, pero las cifras y los
eventos seguirán viniendo de la base.
"""

from __future__ import annotations

from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

from app.db import leer_eventos_del_dia


def generar_informe(fecha: str | None = None, db_path: Path | None = None) -> str:
    fecha = fecha or datetime.now(timezone.utc).strftime("%Y-%m-%d")
    eventos = leer_eventos_del_dia(fecha, path=db_path)
    por_tipo = Counter(e["type"] for e in eventos)
    por_agente = Counter(e["agent"] or "-" for e in eventos)
    por_severidad = Counter(e["severity"] for e in eventos)
    alertas = [e for e in eventos if e["type"] == "alerta"]

    lineas = [
        f"# Informe diario de conservación preventiva — {fecha}",
        "",
        "## Resumen",
        "",
        f"- Eventos registrados: **{len(eventos)}**",
        f"- Por tipo: {dict(por_tipo) or 'ninguno'}",
        f"- Por agente: {dict(por_agente) or 'ninguno'}",
        f"- Por severidad: {dict(por_severidad) or 'ninguno'}",
        f"- Alertas: **{len(alertas)}**",
        "",
        "## Alertas",
        "",
    ]
    if alertas:
        for e in alertas:
            payload = e.get("payload") or "{}"
            lineas.append(f"- `{e['timestamp_utc']}` · {e['agent']} · {payload}")
    else:
        lineas.append("No se registraron alertas en esta fecha.")

    lineas += ["", "## Timeline de eventos", ""]
    if eventos:
        for e in eventos:
            lineas.append(
                f"- `{e['timestamp_utc']}` · **{e['type']}/{e['severity']}` · "
                f"{e['agent'] or '-'} · {e['payload']}"
            )
    else:
        lineas.append("No hay eventos registrados. Verifica que el colector esté activo.")

    lineas += [
        "",
        "---",
        "",
        "Generado por CuradorAI a partir de la tabla `events` "
        "(sin datos simulados).",
        "",
    ]
    return "\n".join(lineas)
