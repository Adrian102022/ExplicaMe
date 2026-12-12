"""Generalist visual scene planner: classifies and parameterizes domain-accurate SVG scenes for ExplicaMe."""
from __future__ import annotations

import math
import re
from typing import Any

import sympy as sp

from .contracts import Plan, Solution
from .development import _short_num
from .scientific import safe_parse


_DEGREE_UNITS = frozenset({"°", "º", "deg", "degree", "degrees", "grado", "grados"})


def _float_input(inputs: dict[str, Any], *names: str) -> float | None:
    for name in names:
        if name in inputs and isinstance(inputs[name].value, (int, float)):
            return float(inputs[name].value)
    return None


def _angle_deg_input(inputs: dict[str, Any], default: float = 40.0) -> tuple[float, bool]:
    """Return `(angle_in_degrees, was_explicit)` without ever exposing raw radians as degrees."""
    for name in ("theta", "theta1", "angle", "angle_deg", "alpha", "ang"):
        d = inputs.get(name)
        if d is not None and isinstance(d.value, (int, float)):
            val = float(d.value)
            if d.unit in _DEGREE_UNITS:
                return val, True
            if d.unit == "rad" and abs(val) <= 2 * math.pi + 1e-6:
                return math.degrees(val), True
            return val, True
    return default, False


def _sample_function_points(expr_text: str, var_name: str = "x", x_min: float = -5.0, x_max: float = 5.0, n: int = 81) -> list[list[float]]:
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


def _is_force_components(spec: Plan, solution: Solution, prompt: str) -> bool:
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
        f"{prompt} {spec.topic}", re.I,
    ))
    return (has_comp_keys or (has_cos_sin and has_pull_context)) and "F" in spec.inputs or (has_cos_sin and has_pull_context)


def plan_visual_scene(
    spec: Plan,
    solution: Solution,
    script: dict[str, Any],
    prompt: str,
    development: dict[str, Any],
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """Select and parameterize a domain-accurate animated visual recreation + 5 narrative shots."""
    inputs = spec.inputs
    raw_inputs = {k: d.value for k, d in inputs.items() if k != "target"}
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
    text_all = f"{prompt} {spec.topic} {spec.discipline or ''}".lower()

    # Default scene descriptor
    scene: dict[str, Any] = {"kind": "math_board"}

    # 1. Force components & pulled sled / inclined tension vector recreation
    if _is_force_components(spec, solution, prompt):
        f_val = _float_input(inputs, "F", "f", "fuerza", "T", "tension") or 60.0
        angle_deg, _ = _angle_deg_input(inputs, 40.0)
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
        shots = [
            {"anchor": script["anchors"][0], "description": f"Escena física: {actor}/{obj} con F={_short_num(f_val)} N a {_short_num(angle_deg)}°",
             "variables": {"F": round(f_val, 4), "theta_deg": round(angle_deg, 4)}},
            {"anchor": script["anchors"][1], "description": f"Fórmulas trigonométricas Fx = F·cos({_short_num(angle_deg)}°) y Fy = F·sin({_short_num(angle_deg)}°)",
             "variables": {"F": round(f_val, 4), "theta_deg": round(angle_deg, 4)}},
            {"anchor": script["anchors"][2], "description": f"Cálculo de componentes Fx = {_short_num(fx_val)} N y Fy = {_short_num(fy_val)} N",
             "variables": dict(solution.answers)},
            {"anchor": script["anchors"][3], "description": f"Comprobación pitagórica √(Fx² + Fy²) = {_short_num(f_val)} N",
             "variables": dict(solution.answers)},
            {"anchor": script["anchors"][4], "description": f"Interpretación física: Fx desliza, Fy eleva",
             "variables": dict(solution.answers)},
        ]
    # 2. Horizontal launch (existing motion scene preserved)
    elif spec.tool.startswith("horizontal"):
        scene = {
            "kind": "horizontal_motion",
            "duration": float(raw_inputs.get("time") or solution.answers["flight"]),
        }
        shots = []
    # 3. Free fall (existing fall scene preserved)
    elif spec.tool == "fall":
        scene = {
            "kind": "free_fall",
            "height": float(raw_inputs["height"]),
            "gravity": float(raw_inputs["gravity"]),
            "duration": math.sqrt(2 * float(raw_inputs["height"]) / float(raw_inputs["gravity"])),
        }
        shots = []
    # 4. Inclined plane
    elif "plano inclinado" in text_all or (any("sin(" in s.formula for s in solution.steps) and "m/s²" in str([s.unit for s in solution.steps]) and "theta" in inputs):
        angle_deg, _ = _angle_deg_input(inputs, 25.0)
        acc = next((float(v) for v in solution.answers.values() if isinstance(v, (int, float))), 4.0)
        scene = {
            "kind": "inclined_plane",
            "angle_deg": round(angle_deg, 3),
            "acceleration": round(acc, 4),
            "mass": _float_input(inputs, "m", "mass"),
        }
        shots = []
    # 5. Simple pendulum
    elif "péndulo" in text_all or "pendulo" in text_all:
        length = _float_input(inputs, "L", "l", "longitud") or 1.0
        period = next((float(v) for k, v in solution.answers.items() if "period" in k.lower() or k == "T"), 2.0)
        scene = {"kind": "pendulum", "length": round(length, 4), "period": round(period, 4)}
        shots = []
    # 6. Spring / Hooke
    elif "hooke" in text_all or "resorte" in text_all or "muelle" in text_all:
        scene = {
            "kind": "spring",
            "k": _float_input(inputs, "k") or 100.0,
            "x": _float_input(inputs, "x") or 0.1,
            "force": next((float(v) for v in solution.answers.values() if isinstance(v, (int, float))), 10.0),
        }
        shots = []
    # 7. Linear force / dynamics / kinematics (F=ma, MRUA, MRU)
    elif spec.tool in ("force", "uniform", "energy") or (
        spec.subject == "physics"
        and any(w in text_all for w in ("fuerza", "aceleración", "cinética", "velocidad", "rapidez", "distancia", "mrua", "mru", "derivada"))
    ):
        acc = float(solution.answers.get("acceleration") or solution.answers.get("acel") or raw_inputs.get("acceleration") or 3.0)
        scene = {
            "kind": "linear_dynamics",
            "mass": _float_input(inputs, "m", "mass") or 5.0,
            "force": _float_input(inputs, "F", "fuerza") or solution.answers.get("force") or solution.answers.get("fuerza"),
            "acceleration": acc,
        }
        shots = []
    # 8. Electricity & Magnetism (circuits, capacitor, Lorentz, Coulomb)
    elif spec.tool in ("ohm_relation", "ohm") or any(w in text_all for w in ("ohm", "resistencia", "voltaje", "corriente", "capacitor", "condensador", "circuito")):
        scene = {
            "kind": "circuit",
            "formula": solution.final()[0].formula,
            "is_capacitor": "capacitor" in text_all or "condensador" in text_all,
            "voltage": _float_input(inputs, "V", "voltage"),
            "current": _float_input(inputs, "I", "current") or (solution.answers.get("answer") if "A" in answers_display[0] else None),
            "resistance": _float_input(inputs, "R", "resistance"),
        }
        shots = []
    elif any(w in text_all for w in ("lorentz", "magnétic", "coulomb", "carga")):
        scene = {
            "kind": "electromagnetism",
            "subkind": "coulomb" if "coulomb" in text_all or ("q1" in inputs and "q2" in inputs) else "lorentz",
            "angle_deg": _angle_deg_input(inputs, 90.0)[0],
            "result_display": answers_display[0],
        }
        shots = []
    # 9. Optics & Waves
    elif any(w in text_all for w in ("snell", "refrac", "índice de refrac", "lente", "focal")):
        t1 = _angle_deg_input(inputs, 40.0)[0]
        t2 = next((float(v) for k, v in solution.answers.items() if "theta" in k.lower() or "angle" in k.lower()), 22.0)
        scene = {
            "kind": "optics",
            "subkind": "lens" if "lente" in text_all or "focal" in text_all else "snell",
            "theta1_deg": round(t1, 2),
            "theta2_deg": round(t2, 2),
            "n1": _float_input(inputs, "n1") or 1.0,
            "n2": _float_input(inputs, "n2") or 1.5,
        }
        shots = []
    elif any(w in text_all for w in ("onda", "longitud de onda", "frecuencia", "fotón", "planck")):
        scene = {
            "kind": "wave",
            "freq": _float_input(inputs, "f"),
            "wavelength": _float_input(inputs, "lam") or solution.answers.get("wavelength"),
        }
        shots = []
    # 10. Thermodynamics / Ideal gas / Calorimetry
    elif any(w in text_all for w in ("gas ideal", "pv = nrt", "presión", "temperatura", "calorimetr", "calor")):
        scene = {
            "kind": "thermo",
            "temperature": _float_input(inputs, "T") or 300.0,
            "pressure": _float_input(inputs, "P") or solution.answers.get("pressure") or 101325.0,
            "volume": _float_input(inputs, "V"),
        }
        shots = []
    # 11. Probability & Statistics
    elif spec.tool == "laplace" or spec.tool == "statistics" or any(w in text_all for w in ("binomial", "poisson", "normal", "probabilidad", "estadíst")):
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
            fav = int(inputs["favorables"].value)
            pos = int(inputs["posibles"].value)
            bars = [{"label": "Favorables", "value": fav, "highlight": True}, {"label": "Otros", "value": max(0, pos - fav), "highlight": False}]
        scene = {"kind": "probability", "bars": bars}
        shots = []
    # 12. Geometry & Trigonometry
    elif spec.tool == "circle" or any(w in text_all for w in ("triángulo", "hipotenusa", "cosenos", "esfera", "cilindro", "círculo", "distancia entre")):
        scene = {
            "kind": "geometry",
            "shape": "circle" if spec.tool == "circle" else "sphere" if "esfera" in text_all else "cylinder" if "cilindro" in text_all else "triangle",
            "radius": _float_input(inputs, "radius", "r"),
            "angle_deg": _angle_deg_input(inputs, 35.0)[0],
        }
        shots = []
    # 13. Cartesian Math Graph (equations, calculus, integrals, derivatives, ODE, extrema, series)
    else:
        ops = (spec.strategy or {}).get("operations", []) if isinstance(spec.strategy, dict) else []
        expr_to_plot = None
        shade_bounds = None
        graph_mode = "curve"
        if spec.tool in ("symbolic_equation", "linear") and "expression" in inputs:
            raw_eq = str(inputs["expression"].value)
            if "=" in raw_eq:
                l_s, r_s = raw_eq.split("=", 1)
                expr_to_plot = f"({l_s}) - ({r_s})"
                graph_mode = "roots"
        elif spec.tool in ("definite_integral", "integral", "derivative") and "expression" in inputs:
            expr_to_plot = str(inputs["expression"].value)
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
        shots = []

    if not shots:
        if spec.tool.startswith("horizontal"):
            labels = ["Avance horizontal", "Distancia recorrida", "Caída vertical", "Efecto de la gravedad", "Desplazamientos"]
        elif spec.tool == "fall" and spec.inputs.get("target") and spec.inputs["target"].value == "impact_time":
            labels = ["Altura de partida", "Descenso acelerado", "Tiempo al cuadrado", "Raíz positiva", "Llegada al suelo"]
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

    # Legacy boolean flags preserved so existing horizontal/fall/force/circuit templates & tests stay 100% compatible
    legacy = {
        "title": spec.topic,
        "motion": spec.tool.startswith("horizontal"),
        "fall": spec.tool == "fall",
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
    if spec.tool == "fall":
        legacy["duration"] = math.sqrt(2 * raw_inputs["height"] / raw_inputs["gravity"])
    if spec.tool.startswith("horizontal"):
        legacy["duration"] = raw_inputs.get("time") or solution.answers["flight"]
    return legacy, shots
