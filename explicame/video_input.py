"""Prepara la carpeta de proyecto que consume el motor videos-explicativos-claude (entrada al vídeo)."""
from __future__ import annotations

import json
import math
from pathlib import Path

from .script import ANCHORS

STYLE = {"musica": "ambient-2", "musica_db": -22, "sfx_db": -10, "voz_fx": "natural"}

SHOT_PLAN = [  # ancla -> lo que se ve (una línea por idea, como pide el motor)
    ("(0 s)", "titular «¿Hasta dónde llega?» + trayectoria completa dibujándose desde 0 s"),
    ("descompón", "la velocidad inicial v0 aparece como flecha a θ"),
    ("horizontal", "se dibuja vx (flecha horizontal, constante)"),
    ("vertical", "se dibuja vy0 (flecha vertical)"),
    ("gravedad", "el balón sale; flecha de g hacia abajo"),
    ("arriba", "el balón llega al vértice; vy = 0"),
    ("máxima", "cota de la altura máxima"),
    ("vuelo", "el balón aterriza; cuenta del tiempo de vuelo"),
    ("alcance", "cota del alcance sobre el suelo"),
]


def _scene_numbers(sol: dict) -> dict:
    i, r = sol["inputs"], sol["results"]
    a = math.radians(i["angle_deg"])
    return {"V0": i["v0"], "ANG": i["angle_deg"], "A_RAD": a, "VX": r["vx"], "VY": r["vy0"], "G": i["g"],
            "T_APEX": r["t_apex"], "T_FLIGHT": r["t_flight"], "H0": i["h0"], "H_MAX": r["h_max"], "RANGE": r["range"]}


def scene_plan(solution):
    i, r = solution["inputs"], solution["results"]
    return [
        {"anchor": anchor, "description": description,
         "variables": {key: (i[key] if key in i else r[key]) for key in keys}}
        for (anchor, description), keys in zip(SHOT_PLAN, (
            ("t_flight", "range"), ("v0", "angle_deg"), ("vx",), ("vy0",), ("g", "h0"),
            ("t_apex", "h_max"), ("h_max",), ("t_flight",), ("range",),
        ), strict=True)
    ]


def build_job(out: Path, problem_text: str, solution: dict, script: dict, template: Path, *, production=None, visual=None) -> dict:
    out = Path(out)
    (out / "voz").mkdir(parents=True, exist_ok=True)
    (out / "resultados").mkdir(exist_ok=True)
    (out / "problem.json").write_text(json.dumps({"text": problem_text, "inputs": solution["inputs"]}, ensure_ascii=False, indent=2), "utf-8")
    (out / "solution.json").write_text(json.dumps(solution, ensure_ascii=False, indent=2), "utf-8")
    (out / "voz.txt").write_text(script["text"], "utf-8")
    (out / "estilo.json").write_text(json.dumps(STYLE, indent=2), "utf-8")
    (out / "script.json").write_text(json.dumps({k: v for k, v in script.items() if k != "text"}, ensure_ascii=False, indent=2), "utf-8")
    sources = ("Texto conceptual generado con IA. Sin verificación matemática."
               if visual and visual.get("concept") else
               "Datos del enunciado en problem.json. Cálculos y fórmulas de Python en solution.json. "
               "Las hipótesis y comprobaciones del proyecto web están en intelligence.json.")
    if visual and visual.get("fall"):
        sources += ("\n\nModelo de caída libre desde el reposo y aceleración terrestre aproximada. "
                    "[NASA Glenn](https://www1.grc.nasa.gov/beginners-guide-to-aeronautics/motion-of-free-falling-object/)")
    (out / "fuentes.md").write_text("# Fuentes\n\n" + sources + "\n", "utf-8")
    plan = SHOT_PLAN
    if production is not None:
        (out / "intelligence.json").write_text(json.dumps(production, ensure_ascii=False, indent=2, allow_nan=False), "utf-8")
        plan = [(shot["anchor"], shot["description"] + " (" + ", ".join(
            f"{name}={value}" for name, value in shot["variables"].items()
        ) + ")") for shot in production["scene_plan"]]
    (out / "plan-de-planos.md").write_text("# Plan de planos\n\n" + "\n".join(f"- **{a}** → {v}" for a, v in plan) + "\n", "utf-8")
    html = Path(template).read_text("utf-8")
    payload = visual if visual is not None else _scene_numbers(solution)
    html = html.replace("/*__NUMS__*/", "const N = " + json.dumps(payload).replace("<", "\\u003c") + ";")
    (out / "escena.html").write_text(html, "utf-8")
    job = {"schema": 1, "status": "ready_for_voice", "engine_input_files": sorted(p.name for p in out.iterdir()),
           "anchors": script.get("anchors", ANCHORS), "next": "voz (ElevenLabs o prueba) -> render.mjs comprobar -> hoja -> video"}
    (out / "job.json").write_text(json.dumps(job, ensure_ascii=False, indent=2), "utf-8")
    return job
