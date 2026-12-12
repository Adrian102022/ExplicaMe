"""Generalist visual scene planner and pre-render coherence validator for ExplicaMe."""
from __future__ import annotations

import json
import math
from pathlib import Path
import re
from typing import Any

import sympy as sp

from .contracts import Plan, Solution
from .development import _short_num
from .scientific import safe_parse
from .units import CONSTANTS


_DEGREE_UNITS = frozenset({"°", "º", "deg", "degree", "degrees", "grado", "grados"})

_PHYSICS_SCENES = frozenset({
    "free_fall",
    "horizontal_motion",
    "vector_pull",
    "inclined_plane",
    "pendulum",
    "spring",
    "linear_dynamics",
    "circuit",
    "electromagnetism",
    "optics",
    "wave",
    "thermo",
})


def _get_inputs_dict(spec: Plan | dict[str, Any]) -> dict[str, dict[str, Any]]:
    raw = spec.get("inputs", {}) if isinstance(spec, dict) else spec.inputs
    out: dict[str, dict[str, Any]] = {}
    for k, v in raw.items():
        if isinstance(v, dict):
            out[k] = v
        else:
            out[k] = {"label": v.label, "value": v.value, "unit": v.unit, "source": v.source}
    return out


def _float_input(inputs: dict[str, dict[str, Any]], *names: str) -> float | None:
    for name in names:
        d = inputs.get(name)
        if d is not None and isinstance(d.get("value"), (int, float)) and not isinstance(d.get("value"), bool):
            return float(d["value"])
    return None


def _input_by_unit(inputs: dict[str, dict[str, Any]], *units_set: str) -> float | None:
    targets = {u.lower() for u in units_set}
    for k, d in inputs.items():
        if k == "target":
            continue
        if str(d.get("unit", "")).strip().lower() in targets and isinstance(d.get("value"), (int, float)):
            return float(d["value"])
    return None


def _verified_value(
    inputs: dict[str, dict[str, Any]],
    solution: Solution | dict[str, Any],
    *names: str,
) -> float | None:
    """Look up a verified numeric value ONLY from inputs, answers, or steps (NEVER invent)."""
    val = _float_input(inputs, *names)
    if val is not None:
        return val
    answers = solution.get("answers") or solution.get("results") or {} if isinstance(solution, dict) else solution.answers
    for name in names:
        v = answers.get(name)
        if isinstance(v, (int, float)) and not isinstance(v, bool):
            return float(v)
    names_l = {n.lower() for n in names}
    steps = solution.get("steps") or [] if isinstance(solution, dict) else solution.steps
    for s in steps:
        sid = (s.get("id", "") if isinstance(s, dict) else s.id).strip()
        sval = s.get("value") if isinstance(s, dict) else s.value
        stitle = (s.get("title", "") if isinstance(s, dict) else s.title).lower()
        if isinstance(sval, (int, float)) and not isinstance(sval, bool):
            if sid.lower() in names_l or any(
                len(n) >= 3 and (n in sid.lower() or re.search(rf"\b{re.escape(n)}\b", stitle))
                for n in names_l
            ):
                return float(sval)
    return None


def _step_or_answer_by_unit(solution: Solution | dict[str, Any], *units_set: str) -> float | None:
    targets = {u.lower() for u in units_set}
    steps = solution.get("steps") or [] if isinstance(solution, dict) else solution.steps
    for s in steps:
        su = (s.get("unit", "") if isinstance(s, dict) else s.unit).strip().lower()
        sv = s.get("value") if isinstance(s, dict) else s.value
        if su in targets and isinstance(sv, (int, float)) and not isinstance(sv, bool):
            return float(sv)
    return None


def _angle_deg_input(inputs: dict[str, dict[str, Any]]) -> float | None:
    """Return verified angle in degrees without inventing any fallback value."""
    for name in ("theta", "theta1", "angle", "angle_deg", "alpha", "ang"):
        d = inputs.get(name)
        if d is not None and isinstance(d.get("value"), (int, float)) and not isinstance(d.get("value"), bool):
            val = float(d["value"])
            u = str(d.get("unit", "")).strip()
            if u in _DEGREE_UNITS:
                return val
            if u == "rad" and abs(val) <= 2 * math.pi + 1e-6:
                return math.degrees(val)
            return val
    return None


def _sample_function_points(
    expr_text: str, var_name: str = "x", x_min: float = -5.0, x_max: float = 5.0, n: int = 81
) -> list[list[float]]:
    """Deterministically sample y = f(x) in Python via SymPy lambdify for Cartesian graph scenes."""
    try:
        expr = safe_parse(expr_text)
        sym = sp.Symbol(var_name, real=True)
        if sym not in expr.free_symbols:
            sym = next(iter(expr.free_symbols), sym)
        f = sp.lambdify(sym, expr, modules=["math"])
    except Exception:
        return []
    pts: list[list[float]] = []
    span = max(x_max - x_min, 1e-3)
    for i in range(n):
        x = x_min + span * i / max(1, n - 1)
        try:
            y = float(f(x))
            if math.isfinite(y) and abs(y) < 1e6:
                pts.append([round(x, 4), round(y, 4)])
        except Exception:
            continue
    return pts


def _is_force_components(inputs: dict[str, dict[str, Any]], solution: Solution, text_all: str) -> bool:
    ans_keys = {k.lower() for k in solution.answers}
    has_comp_keys = (
        any("fx" in k or "horizontal" in k for k in ans_keys)
        and any("fy" in k or "vertical" in k for k in ans_keys)
    )
    has_cos_sin = any("cos(" in s.formula for s in solution.steps) and any(
        "sin(" in s.formula or "sen(" in s.formula for s in solution.steps
    )
    has_pull_context = bool(re.search(
        r"\b(?:trineo|cuerda|jala|tira|tir[oó]n|componentes?(?:\s+rectangulares)?|elevar|suelo)\b",
        text_all, re.I,
    ))
    f_val = _float_input(inputs, "F", "f", "fuerza", "T", "tension")
    ang = _angle_deg_input(inputs)
    return f_val is not None and ang is not None and (has_comp_keys or (has_cos_sin and has_pull_context))


def _is_free_fall(spec: Plan, inputs: dict[str, dict[str, Any]], solution: Solution, text_all: str) -> bool:
    if spec.tool == "fall":
        return True
    if spec.subject != "physics":
        return False
    is_oblique_or_horiz = bool(re.search(
        r"\b(?:tiro\s+parab[oó]lico|horizontalmente|plano\s+inclinado|pendiente|p[ée]ndulo|resorte|muelle|trineo|frenado|carrito)\b",
        text_all, re.I,
    ))
    if is_oblique_or_horiz:
        return False
    mentions_fall = bool(re.search(
        r"\b(?:ca[ií]da\s+libre|se\s+deja\s+caer|deja\s+caer|soltamos|cae\s+desde|impacto\s+contra\s+el\s+suelo|choque\s+contra\s+el\s+suelo)\b",
        text_all, re.I,
    ))
    uses_gravity_height = (
        _float_input(inputs, "height", "h", "h0", "altura", "y", "y0") is not None
        and (
            "g" in (spec.strategy or {}).get("constants", [])
            or _float_input(inputs, "gravity", "g") is not None
            or any("g" in s.substitution.lower() or "2*g*h" in s.formula.lower() or "2*h/g" in s.formula.lower() for s in solution.steps)
        )
    )
    return mentions_fall and uses_gravity_height


def _collect_verified_numbers(spec: Plan | dict[str, Any], solution: Solution | dict[str, Any]) -> set[float]:
    allowed: set[float] = set()
    inputs = _get_inputs_dict(spec)
    for k, d in inputs.items():
        if k == "target":
            continue
        v = d.get("value")
        if isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v):
            allowed.add(float(v))
            if str(d.get("unit", "")).strip() == "rad":
                allowed.add(math.degrees(float(v)))
            if str(d.get("unit", "")).strip() in _DEGREE_UNITS:
                allowed.add(math.radians(float(v)))
    answers = solution.get("answers") or solution.get("results") or {} if isinstance(solution, dict) else solution.answers
    for v in answers.values():
        if isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v):
            allowed.add(float(v))
    steps = solution.get("steps") or [] if isinstance(solution, dict) else solution.steps
    for s in steps:
        sv = s.get("value") if isinstance(s, dict) else s.value
        if isinstance(sv, (int, float)) and not isinstance(sv, bool) and math.isfinite(sv):
            allowed.add(float(sv))
        # Parse sub-values embedded in substitution (e.g. "g=9.8, h=50")
        sub = s.get("substitution", "") if isinstance(s, dict) else s.substitution
        for m in re.finditer(r"(-?\d+(?:\.\d+)?)", str(sub)):
            try:
                allowed.add(float(m.group(1)))
            except ValueError:
                pass
    for c in CONSTANTS.values():
        allowed.add(float(c.value))
    strategy = spec.get("strategy") if isinstance(spec, dict) else spec.strategy
    if isinstance(strategy, dict) and "g" in (strategy.get("constants") or []):
        allowed.add(9.8)
    return allowed


def _num_is_verified(val: float, allowed: set[float]) -> bool:
    return any(math.isclose(val, ref, rel_tol=1e-2, abs_tol=1e-2) for ref in allowed)


def validate_scene_coherence(
    visual: dict[str, Any],
    spec: Plan | dict[str, Any],
    solution: Solution | dict[str, Any],
    prompt: str = "",
) -> tuple[bool, list[str]]:
    """Mandatory pre-render validation gate: verify phenomenon, magnitudes, units, and formulas match."""
    errors: list[str] = []
    scene = visual.get("scene") if isinstance(visual.get("scene"), dict) else {}
    kind = scene.get("kind", "math_board")
    subject = spec.get("subject", "") if isinstance(spec, dict) else spec.subject
    tool = spec.get("tool", "") if isinstance(spec, dict) else spec.tool
    topic = spec.get("topic", "") if isinstance(spec, dict) else spec.topic
    method = spec.get("method", "") if isinstance(spec, dict) else (spec.method or "")
    discipline = spec.get("discipline", "") if isinstance(spec, dict) else (spec.discipline or "")
    inputs = _get_inputs_dict(spec)
    text_all = f"{prompt} {topic} {method} {discipline}".lower()

    # 1. Neutral math visualization is always phenomenon-safe
    if kind != "math_board":
        if subject == "math" and kind in _PHYSICS_SCENES:
            errors.append(f"Un problema de matemáticas no puede usar una escena física ('{kind}').")
        if re.search(r"\bca[ií]da\s+libre\b", text_all) and not re.search(r"\bhorizontalmente|oblicu|parab[oó]lic\b", text_all):
            if kind != "free_fall":
                errors.append(f"Un problema de caída libre no puede representarse como '{kind}'.")
        if kind == "free_fall" and not (
            tool == "fall"
            or re.search(r"\b(?:ca[ií]da\s+libre|se\s+deja\s+caer|deja\s+caer|cae\s+desde)\b", text_all)
        ):
            errors.append("La escena 'free_fall' solo corresponde a problemas de caída vertical.")
        if kind == "horizontal_motion" and not (
            tool.startswith("horizontal") or re.search(r"\b(?:horizontalmente|barranco|plataforma)\b", text_all)
        ):
            errors.append("La escena 'horizontal_motion' solo corresponde a lanzamientos horizontales.")
        if kind == "vector_pull" and not re.search(r"\b(?:fuerza|trineo|cuerda|jala|tira|componente|tensi[oó]n)\b", text_all):
            errors.append("La escena 'vector_pull' no corresponde al fenómeno del enunciado.")
        if kind == "inclined_plane" and not re.search(r"\b(?:plano\s+inclinado|rampa)\b", text_all):
            errors.append("La escena 'inclined_plane' requiere explícitamente un plano inclinado con ángulo.")
        if kind == "circuit" and not (
            tool in ("ohm", "ohm_relation")
            or re.search(r"\b(?:ohm|voltaje|corriente|resistencia|capacitor|condensador|circuito)\b", text_all)
        ):
            errors.append("La escena 'circuit' no corresponde al tema del problema.")
        if kind == "optics" and not re.search(r"\b(?:snell|refrac|lente|focal|[oó]ptic)\b", text_all):
            errors.append("La escena 'optics' no corresponde al tema del problema.")
        if kind == "thermo" and not re.search(r"\b(?:gas\s+ideal|pv\s*=\s*nrt|presi[oó]n|temperatura|calor)\b", text_all):
            errors.append("La escena 'thermo' no corresponde al tema del problema.")

    # 2. Verify all physical magnitudes present inside scene match Python-verified values (ZERO invented defaults)
    allowed = _collect_verified_numbers(spec, solution)
    numeric_scene_fields = (
        "height", "gravity", "v0", "v_impact", "force", "angle_deg", "fx", "fy",
        "mass", "acceleration", "velocity", "distance", "length", "period",
        "k", "x", "voltage", "current", "resistance", "n1", "n2", "theta1_deg", "theta2_deg",
        "freq", "wavelength", "temperature", "pressure", "volume", "radius",
    )
    for fld in numeric_scene_fields:
        val = scene.get(fld)
        if isinstance(val, (int, float)) and not isinstance(val, bool):
            # Allow computed fx/fy even if one wasn't directly a standalone answer, or complement 90-angle
            if not _num_is_verified(float(val), allowed):
                errors.append(f"La magnitud visual '{fld}={val}' no coincide con ningún dato ni resultado verificado por Python.")

    # Extra unit consistency checks
    if kind == "free_fall":
        if not isinstance(scene.get("height"), (int, float)) or float(scene["height"]) <= 0:
            errors.append("La escena de caída libre requiere altura positiva verificada.")
        if not isinstance(scene.get("gravity"), (int, float)) or float(scene["gravity"]) <= 0:
            errors.append("La escena de caída libre requiere gravedad verificada.")
    if kind == "vector_pull":
        if not isinstance(scene.get("force"), (int, float)) or not isinstance(scene.get("angle_deg"), (int, float)):
            errors.append("La escena vectorial requiere fuerza y ángulo verificados.")

    # 3. Verify that operation formulas in frames correspond to computed steps
    steps = solution.get("steps") or [] if isinstance(solution, dict) else solution.steps
    step_formulas = {
        re.sub(r"\s+", "", (s.get("formula", "") if isinstance(s, dict) else s.formula)).lower()
        for s in steps
    }
    for fr in visual.get("frames") or []:
        if fr.get("step_id") in ("_setup", "_verify"):
            continue
        ff = re.sub(r"\s+", "", str(fr.get("formula", ""))).lower().replace("·", "*")
        if ff and step_formulas and not any(
            ff == sf.replace("·", "*") or ff in sf.replace("·", "*") or sf.replace("·", "*") in ff
            for sf in step_formulas if sf
        ):
            errors.append(f"La fórmula visual '{fr.get('formula')}' no coincide con el método resuelto en Python.")

    return not errors, errors


def validate_job_scene_before_render(job: Path) -> None:
    """Validate `escena.html` embedded data against `intelligence.json` and `solution.json` before Chromium render."""
    html_path = job / "escena.html"
    intel_path = job / "intelligence.json"
    sol_path = job / "solution.json"
    if not (html_path.is_file() and intel_path.is_file() and sol_path.is_file()):
        return
    html = html_path.read_text("utf-8")
    m = re.search(r"const\s+N\s*=\s*(\{.*?\});\s*\n", html)
    if not m:
        raise ValueError("La escena HTML no contiene el objeto estructurado N para validación previa al render.")
    visual = json.loads(m.group(1))
    intel = json.loads(intel_path.read_text("utf-8"))
    sol = json.loads(sol_path.read_text("utf-8"))
    spec = intel.get("problem_spec")
    if not isinstance(spec, dict) or spec.get("tool") in ("concept_math", "concept_physics", "concept_chemistry", "concept_academic"):
        return
    # Merge step calculation data from intel if available for formula cross-check
    calc = intel.get("calculation") or sol
    sol_for_check = {
        "steps": calc.get("steps", sol.get("steps", [])),
        "answers": calc.get("results", sol.get("results", {})),
    }
    ok, reasons = validate_scene_coherence(visual, spec, sol_for_check, prompt=intel.get("source_text", ""))
    if not ok:
        raise ValueError("Escena visual rechazada antes del render: " + " | ".join(reasons))


def plan_visual_scene(
    spec: Plan,
    solution: Solution,
    script: dict[str, Any],
    prompt: str,
    development: dict[str, Any],
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """Select and parameterize a domain-accurate animated visual recreation + 5 narrative shots."""
    inputs = _get_inputs_dict(spec)
    raw_inputs = {k: d["value"] for k, d in inputs.items() if k != "target"}
    frames = development.get("frames") or [
        {
            "stage": "Desarrollo",
            "title": s.title,
            "formula": s.formula,
            "substitution": s.substitution,
            "intermediate": s.substitution,
            "answer": s.display,
            "short_answer": s.display,
            "note": s.explanation,
            "step_id": s.id,
        }
        for s in solution.steps
    ]
    answers_display = [f"{s.title}: {s.display}" for s in solution.final()]
    text_all = f"{prompt} {spec.topic} {spec.method or ''} {spec.discipline or ''}".lower()

    scene: dict[str, Any] = {"kind": "math_board", "neutral": True}
    custom_shots: list[dict[str, Any]] = []

    # --- A. Physics scenes (ONLY when subject == 'physics') ---
    if spec.subject == "physics":
        # 1. Force vector decomposition into Fx & Fy
        if _is_force_components(inputs, solution, text_all):
            f_val = _float_input(inputs, "F", "f", "fuerza", "T", "tension")
            angle_deg = _angle_deg_input(inputs)
            if f_val is not None and angle_deg is not None:
                wrt_vert = bool(re.search(r"con\s+la\s+vertical", text_all))
                eff_deg = 90.0 - angle_deg if wrt_vert else angle_deg
                rad = math.radians(eff_deg)
                fx_val = next(
                    (float(v) for k, v in solution.answers.items() if isinstance(v, (int, float)) and ("fx" in k.lower() or "horiz" in k.lower())),
                    f_val * math.cos(rad),
                )
                fy_val = next(
                    (float(v) for k, v in solution.answers.items() if isinstance(v, (int, float)) and ("fy" in k.lower() or "vert" in k.lower())),
                    f_val * math.sin(rad),
                )
                actor = "child" if re.search(r"\b(?:niñ[oa]|chico|chica|persona|estudiante|hombre|mujer)\b", text_all) else "puller"
                obj = "sled" if re.search(r"\btrineo\b", text_all) else "crate"
                scene = {
                    "kind": "vector_pull",
                    "actor": actor,
                    "object": obj,
                    "has_rope": True,
                    "force": round(f_val, 4),
                    "angle_deg": round(angle_deg, 4),
                    "eff_angle_deg": round(eff_deg, 4),
                    "fx": round(fx_val, 4),
                    "fy": round(fy_val, 4),
                    "fx_label": f"Fx = {_short_num(fx_val)} N",
                    "fy_label": f"Fy = {_short_num(fy_val)} N",
                    "force_label": f"F = {_short_num(f_val)} N",
                    "angle_label": f"θ = {_short_num(angle_deg)}°",
                    "fx_meaning": "Tira hacia adelante por el suelo",
                    "fy_meaning": "Tiende a elevar y aliviar el peso",
                }
                custom_shots = [
                    {"anchor": script["anchors"][0], "description": f"Escena física: {actor}/{obj} con F={_short_num(f_val)} N a {_short_num(angle_deg)}°",
                     "variables": {"F": round(f_val, 4), "theta_deg": round(angle_deg, 4)}},
                    {"anchor": script["anchors"][1], "description": f"Fórmulas trigonométricas Fx = F·cos({_short_num(angle_deg)}°) y Fy = F·sin({_short_num(angle_deg)}°)",
                     "variables": {"F": round(f_val, 4), "theta_deg": round(angle_deg, 4)}},
                    {"anchor": script["anchors"][2], "description": f"Cálculo de componentes Fx = {_short_num(fx_val)} N y Fy = {_short_num(fy_val)} N",
                     "variables": dict(solution.answers)},
                    {"anchor": script["anchors"][3], "description": f"Comprobación pitagórica √(Fx² + Fy²) = {_short_num(f_val)} N",
                     "variables": dict(solution.answers)},
                    {"anchor": script["anchors"][4], "description": "Interpretación física: Fx desliza, Fy eleva",
                     "variables": dict(solution.answers)},
                ]

        # 2. Horizontal projectile launch off platform/cliff
        elif spec.tool.startswith("horizontal"):
            scene = {
                "kind": "horizontal_motion",
                "duration": float(raw_inputs.get("time") or solution.answers["flight"]),
            }

        # 3. Free fall (handles BOTH catalog `fall` AND `general_solver` free fall!)
        elif _is_free_fall(spec, inputs, solution, text_all):
            h_val = _verified_value(inputs, solution, "height", "h", "h0", "altura", "y", "y0")
            g_val = _verified_value(inputs, solution, "gravity", "g")
            if g_val is None and "g" in (spec.strategy or {}).get("constants", []):
                g_val = CONSTANTS["g"].value
            v0_val = _verified_value(inputs, solution, "v0", "vi") or 0.0
            # A single answer may represent either speed or time. Bind by unit.
            v_imp = _verified_value(inputs, solution, "v_impacto", "impact_speed", "v_final")
            if v_imp is None:
                v_imp = _step_or_answer_by_unit(solution, "m/s")
            t_fall = _verified_value(inputs, solution, "t_caida", "impact_time")
            if t_fall is None:
                t_fall = _step_or_answer_by_unit(solution, "s")
            if t_fall is None and h_val and g_val:
                t_fall = math.sqrt(2 * h_val / g_val)
            if h_val and g_val and h_val > 0 and g_val > 0 and t_fall and t_fall > 0:
                scene = {
                    "kind": "free_fall",
                    "height": round(h_val, 4),
                    "gravity": round(g_val, 4),
                    "duration": round(t_fall, 4),
                    "v0": round(v0_val, 4),
                    **({"v_impact": round(v_imp, 4)} if v_imp is not None else {}),
                }

        # 4. Inclined plane (MUST have explicit ramp/inclined plane AND explicit verified angle!)
        elif re.search(r"\b(?:plano\s+inclinado|rampa)\b", text_all) and _angle_deg_input(inputs) is not None:
            ang = _angle_deg_input(inputs)
            acc = _verified_value(inputs, solution, "acceleration", "a", "acel") or _step_or_answer_by_unit(solution, "m/s²", "m/s^2")
            if ang is not None and acc is not None:
                scene = {
                    "kind": "inclined_plane",
                    "angle_deg": round(ang, 3),
                    "acceleration": round(acc, 4),
                    "mass": _float_input(inputs, "m", "mass"),
                }

        # 5. Simple pendulum (real L and T required)
        elif re.search(r"\bp[ée]ndulo\b", text_all):
            length = _float_input(inputs, "L", "l", "longitud")
            period = _verified_value(inputs, solution, "period", "T") or _step_or_answer_by_unit(solution, "s")
            if length is not None and period is not None:
                scene = {"kind": "pendulum", "length": round(length, 4), "period": round(period, 4)}

        # 6. Hooke's law / spring (real k and x required)
        elif re.search(r"\b(?:hooke|resorte|muelle)\b", text_all):
            k_val = _float_input(inputs, "k")
            x_val = _float_input(inputs, "x", "deformacion")
            f_val = _verified_value(inputs, solution, "force", "F", "fuerza") or _step_or_answer_by_unit(solution, "N")
            if k_val is not None and x_val is not None and f_val is not None:
                scene = {"kind": "spring", "k": round(k_val, 4), "x": round(x_val, 4), "force": round(f_val, 4)}

        # 7. Circuits (Ohm / resistor / capacitor)
        elif spec.tool in ("ohm_relation", "ohm") or re.search(
            r"\b(?:ohm|resistencia|voltaje|corriente|intensidad|capacitor|condensador|circuito)\b", text_all
        ):
            scene = {
                "kind": "circuit",
                "formula": solution.final()[0].formula,
                "is_capacitor": "capacitor" in text_all or "condensador" in text_all,
                "voltage": _verified_value(inputs, solution, "V", "voltage"),
                "current": _verified_value(inputs, solution, "I", "current") or _step_or_answer_by_unit(solution, "A"),
                "resistance": _verified_value(inputs, solution, "R", "resistance"),
            }

        # 8. Electromagnetism (Lorentz / Coulomb)
        elif re.search(r"\b(?:lorentz|magn[ée]tic|coulomb|carga(?:s)?\s+el[ée]ctrica)\b", text_all):
            ang = _angle_deg_input(inputs)
            scene = {
                "kind": "electromagnetism",
                "subkind": "coulomb" if "coulomb" in text_all or ("q1" in inputs and "q2" in inputs) else "lorentz",
                **({"angle_deg": round(ang, 2)} if ang is not None else {}),
                "result_display": answers_display[0],
            }

        # 9. Optics & Waves
        elif re.search(r"\b(?:snell|refrac|[íi]ndice\s+de\s+refrac|lente|distancia\s+focal)\b", text_all):
            t1 = _angle_deg_input(inputs)
            t2 = _verified_value(inputs, solution, "theta2", "angle2") or _step_or_answer_by_unit(solution, "°")
            n1 = _float_input(inputs, "n1")
            n2 = _float_input(inputs, "n2")
            if "lente" in text_all or "focal" in text_all:
                scene = {"kind": "optics", "subkind": "lens"}
            elif t1 is not None and t2 is not None and n1 is not None and n2 is not None:
                scene = {
                    "kind": "optics",
                    "subkind": "snell",
                    "theta1_deg": round(t1, 2),
                    "theta2_deg": round(t2, 2),
                    "n1": n1,
                    "n2": n2,
                }

        elif re.search(r"\b(?:onda|longitud\s+de\s+onda|frecuencia|fot[oó]n|planck)\b", text_all):
            scene = {
                "kind": "wave",
                "freq": _float_input(inputs, "f"),
                "wavelength": _verified_value(inputs, solution, "lam", "wavelength"),
            }

        # 10. Thermodynamics / Ideal gas / Calorimetry (ONLY verified numbers, NEVER defaults)
        elif re.search(r"\b(?:gas\s+ideal|pv\s*=\s*nrt|presi[oó]n|temperatura|calorimetr|calor\s+espec[íi]fico)\b", text_all):
            t_val = _verified_value(inputs, solution, "T", "temperature") or _step_or_answer_by_unit(solution, "K")
            p_val = _verified_value(inputs, solution, "P", "pressure") or _step_or_answer_by_unit(solution, "Pa")
            v_val = _verified_value(inputs, solution, "V", "volume") or _input_by_unit(inputs, "m³")
            if t_val is not None or p_val is not None:
                scene = {
                    "kind": "thermo",
                    **({"temperature": round(t_val, 3)} if t_val is not None else {}),
                    **({"pressure": round(p_val, 3)} if p_val is not None else {}),
                    **({"volume": round(v_val, 6)} if v_val is not None else {}),
                }

        # 11. Linear motion / Braking / Force-Mass dynamics (NEVER invent 5 kg or 3 m/s²!)
        elif spec.tool in ("force", "uniform", "energy") or re.search(
            r"\b(?:fuerza|aceleraci[oó]n|cin[ée]tica|velocidad|rapidez|frenado|retardadora|fricci[oó]n|mrua|mru)\b", text_all
        ):
            mass_v = _float_input(inputs, "m", "mass") or _input_by_unit(inputs, "kg")
            acc_v = _verified_value(inputs, solution, "acceleration", "acel", "accel", "a") or _step_or_answer_by_unit(solution, "m/s²", "m/s^2")
            force_v = _verified_value(inputs, solution, "force", "fuerza", "F_brake", "F") or _step_or_answer_by_unit(solution, "N")
            vel_v = _verified_value(inputs, solution, "v_final", "v", "speed") or _input_by_unit(inputs, "m/s")
            dist_v = _verified_value(inputs, solution, "distance", "d", "s", "x") or _input_by_unit(inputs, "m")
            is_braking = bool(re.search(r"\b(?:fren|retardadora|detener|desaceler|fricci[oó]n)\b", text_all))
            if any(x is not None for x in (acc_v, force_v, vel_v, dist_v)):
                scene = {
                    "kind": "linear_dynamics",
                    "braking": is_braking,
                    **({"mass": round(mass_v, 4)} if mass_v is not None else {}),
                    **({"force": round(force_v, 4)} if force_v is not None else {}),
                    **({"acceleration": round(acc_v, 4)} if acc_v is not None else {}),
                    **({"velocity": round(vel_v, 4)} if vel_v is not None else {}),
                    **({"distance": round(dist_v, 4)} if dist_v is not None else {}),
                }

    # --- B. Math & Applied Science Scenes ---
    elif spec.tool == "laplace" or spec.tool == "statistics" or re.search(
        r"\b(?:binomial|poisson|normal|probabilidad|estad[íi]st)\b", text_all
    ):
        bars = []
        n_m = re.search(r"\bn\s*=\s*(\d+)", prompt)
        p_m = re.search(r"\bp\s*=\s*([0-9.]+)", prompt)
        k_m = re.search(r"\bk\s*=\s*(\d+)", prompt)
        if n_m and p_m and "binomial" in text_all:
            n_v, p_v = int(n_m.group(1)), float(p_m.group(1))
            k_target = int(k_m.group(1)) if k_m else 0
            start_k = max(0, k_target - 3)
            end_k = min(n_v, start_k + 6)
            for ki in range(start_k, end_k + 1):
                prob = math.comb(n_v, ki) * (p_v ** ki) * ((1 - p_v) ** (n_v - ki))
                bars.append({"label": f"k={ki}", "value": round(prob, 4), "highlight": ki == k_target})
        elif spec.tool == "laplace" and "favorables" in inputs and "posibles" in inputs:
            fav = int(inputs["favorables"]["value"])
            pos = int(inputs["posibles"]["value"])
            bars = [{"label": "Favorables", "value": fav, "highlight": True}, {"label": "Otros", "value": max(0, pos - fav), "highlight": False}]
        if bars:
            scene = {"kind": "probability", "bars": bars}

    elif spec.tool == "circle" or re.search(r"\b(?:tri[áa]ngulo|hipotenusa|cosenos|esfera|cilindro|c[íi]rculo|distancia\s+entre)\b", text_all):
        ang = _angle_deg_input(inputs)
        rad = _float_input(inputs, "radius", "r")
        scene = {
            "kind": "geometry",
            "shape": "circle" if spec.tool == "circle" else "sphere" if "esfera" in text_all else "cylinder" if "cilindro" in text_all else "triangle",
            **({"radius": round(rad, 4)} if rad is not None else {}),
            **({"angle_deg": round(ang, 2)} if ang is not None else {}),
        }

    else:
        ops = (spec.strategy or {}).get("operations", []) if isinstance(spec.strategy, dict) else []
        expr_to_plot = None
        shade_bounds = None
        graph_mode = "curve"
        if spec.tool in ("symbolic_equation", "linear") and "expression" in inputs:
            raw_eq = str(inputs["expression"]["value"])
            if "=" in raw_eq:
                l_s, r_s = raw_eq.split("=", 1)
                expr_to_plot = f"({l_s}) - ({r_s})"
                graph_mode = "roots"
        elif spec.tool in ("definite_integral", "integral", "derivative") and "expression" in inputs:
            expr_to_plot = str(inputs["expression"]["value"])
            if spec.tool == "definite_integral":
                m_b = re.search(r"(?:de|entre|desde)\s+(-?[\d.]+)\s+(?:a|y|hasta)\s+(-?[\d.]+)", expr_to_plot, re.I)
                m_fn = re.search(r"(?:integra(?:l)?(?:\s+definida)?(?:\s+de)?|∫)\s+(.+?)\s+(?:d[xX]\s+)?(?:entre|desde|de)", expr_to_plot, re.I)
                if m_fn:
                    expr_to_plot = re.sub(r"\s+dx$", "", m_fn.group(1), flags=re.I)
                if m_b:
                    shade_bounds = [float(m_b.group(1)), float(m_b.group(2))]
                graph_mode = "integral"
            elif spec.tool == "derivative":
                graph_mode = "derivative"
        elif ops:
            op0 = ops[0]
            k0 = op0.get("kind", "")
            if k0 == "solve_ode":
                sol_str = str(solution.final()[0].value)
                if "=" in sol_str:
                    expr_to_plot = sol_str.split("=", 1)[1].strip()
                    graph_mode = "ode"
            elif k0 in ("integrate_definite", "integrate_indefinite"):
                expr_to_plot = op0.get("expression", "")
                if k0 == "integrate_definite":
                    try:
                        lo_f = float(safe_parse(op0.get("lower", "0")).evalf())
                        hi_f = float(safe_parse(op0.get("upper", "1")).evalf())
                        shade_bounds = [lo_f, hi_f]
                        graph_mode = "integral"
                    except Exception:
                        pass
            elif k0 in ("differentiate", "extrema", "series", "limit"):
                expr_to_plot = op0.get("expression", "")
                graph_mode = "derivative" if k0 == "differentiate" else "curve"
            elif k0 == "solve_equation" and "=" in op0.get("expression", ""):
                l_s, r_s = op0["expression"].split("=", 1)
                expr_to_plot = f"({l_s}) - ({r_s})"
                graph_mode = "roots"

        if expr_to_plot:
            lo, hi = (-2.0, 5.0)
            if shade_bounds:
                pad = max(1.0, abs(shade_bounds[1] - shade_bounds[0]) * 0.4)
                lo, hi = min(shade_bounds) - pad, max(shade_bounds) + pad
            pts = _sample_function_points(expr_to_plot, "x", lo, hi)
            if pts:
                scene = {
                    "kind": "math_graph",
                    "mode": graph_mode,
                    "expression": expr_to_plot,
                    "points": pts,
                    "shade_bounds": shade_bounds,
                }

    # --- Build shots ---
    if custom_shots:
        shots = custom_shots
    elif spec.tool.startswith("horizontal"):
        labels = ["Avance horizontal", "Distancia recorrida", "Caída vertical", "Efecto de la gravedad", "Desplazamientos"]
        shots = [
            {"anchor": anchor, "description": label, "variables": raw_inputs if i == 0 else solution.answers}
            for i, (anchor, label) in enumerate(zip(script["anchors"], labels, strict=True))
        ]
    elif scene["kind"] == "free_fall":
        labels = ["Altura de partida", "Descenso vertical", "Efecto de la gravedad", "Evolución de velocidad", "Resultado e impacto"]
        shots = [
            {"anchor": anchor, "description": label, "variables": raw_inputs if i == 0 else solution.answers}
            for i, (anchor, label) in enumerate(zip(script["anchors"], labels, strict=True))
        ]
    else:
        labels = [
            "Identificación de datos e incógnitas",
            "Fórmula y modelo",
            "Sustitución de valores",
            "Comprobación del cálculo",
            "Resultado e interpretación",
        ]
        shots = [
            {"anchor": anchor, "description": label, "variables": raw_inputs if i == 0 else solution.answers}
            for i, (anchor, label) in enumerate(zip(script["anchors"], labels, strict=True))
        ]

    # Legacy `fall` template strictly preserved for catalog `tool == 'fall'` (`height` & `gravity` in raw_inputs)
    is_legacy_fall = spec.tool == "fall" and "height" in raw_inputs and "gravity" in raw_inputs
    legacy = {
        "title": spec.topic,
        "motion": spec.tool.startswith("horizontal"),
        "fall": is_legacy_fall,
        "force": scene["kind"] == "linear_dynamics" and spec.tool == "force",
        "circuit": scene["kind"] == "circuit",
        "circuit_formula": solution.final()[0].formula if scene["kind"] == "circuit" else "",
        "inputs": raw_inputs,
        "frames": frames,
        "anchors": script["anchors"],
        "answers": answers_display,
        "development": development,
        "scene": scene,
    }
    if spec.tool == "force" and "force" in solution.answers:
        legacy["force_value"] = solution.answers["force"]
    if is_legacy_fall:
        legacy["duration"] = math.sqrt(2 * raw_inputs["height"] / raw_inputs["gravity"])
    if spec.tool.startswith("horizontal"):
        legacy["duration"] = raw_inputs.get("time") or solution.answers["flight"]

    # Mandatory Coherence Validation Gate: if proposed physical scene is incoherent, fall back safely to neutral math_board!
    ok, reasons = validate_scene_coherence(legacy, spec, solution, prompt=prompt)
    if not ok:
        legacy["scene"] = {"kind": "math_board", "neutral": True, "fallback_reasons": reasons}
        legacy["motion"] = False
        legacy["fall"] = False
        legacy["force"] = False
        legacy["circuit"] = False
    return legacy, shots
