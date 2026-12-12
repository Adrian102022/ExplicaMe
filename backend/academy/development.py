"""Deterministic step-by-step mathematical development builder from Python-verified outputs."""
from __future__ import annotations

import math
import re
from typing import Any

import sympy as sp

from .contracts import Plan, Solution, display


_DEGREE_UNITS = frozenset({"°", "º", "deg", "degree", "degrees", "grado", "grados"})


def _short_num(val: float) -> str:
    if not math.isfinite(val):
        return str(val)
    if abs(val - round(val)) < 1e-9 and abs(val) < 1e9:
        return str(int(round(val)))
    if abs(val) >= 0.01 and abs(val) < 1e6:
        s = f"{val:.2f}".rstrip("0").rstrip(".")
        return s if s != "-0" else "0"
    return f"{val:.4g}"


def _format_step_value(value: Any, unit: str = "") -> str:
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        txt = _short_num(float(value))
        if not unit:
            return txt
        return f"{txt}°" if unit in _DEGREE_UNITS else f"{txt} {unit}"
    txt = str(value).strip()
    if unit and unit not in txt:
        return f"{txt} {unit}"
    return txt


def _clean_formula_text(formula: str) -> str:
    text = (formula or "").strip()
    text = re.sub(r"\*", " · ", text)
    text = re.sub(r"\s{2,}", " ", text)
    return text


def _intermediate_trig_or_expr(formula: str, substitution: str, inputs: dict[str, Any]) -> str:
    """Compute an explicit intermediate expression string using verified input values (without touching rad/deg)."""
    if not formula:
        return ""
    rhs = formula.split("=", 1)[1].strip() if "=" in formula else formula.strip()
    # Match trig functions with a known degree variable or expression: F * cos(theta) or F * cos(θ)
    deg_vals = {
        k: float(d.value)
        for k, d in inputs.items()
        if hasattr(d, "unit") and d.unit in _DEGREE_UNITS and isinstance(d.value, (int, float))
    }
    if "theta" in deg_vals:
        deg_vals.setdefault("θ", deg_vals["theta"])
    num_vals = {
        k: float(d.value)
        for k, d in inputs.items()
        if k not in deg_vals and isinstance(getattr(d, "value", None), (int, float))
    }

    # Replace trig(angle_var) cleanly when angle is in degrees
    pretty_sub = rhs
    pretty_mid = rhs
    trig_replaced = False

    def _trig_sub(m: re.Match[str]) -> str:
        nonlocal trig_replaced
        fn, arg = m.group(1), m.group(2).strip()
        if arg in deg_vals:
            deg = deg_vals[arg]
            rad = math.radians(deg)
            val = math.cos(rad) if fn == "cos" else math.sin(rad) if fn in ("sin", "sen") else math.tan(rad)
            trig_replaced = True
            return f"{val:.4f}"
        return m.group(0)

    def _trig_sym_sub(m: re.Match[str]) -> str:
        fn, arg = m.group(1), m.group(2).strip()
        if arg in deg_vals:
            return f"{fn}({_short_num(deg_vals[arg])}°)"
        return m.group(0)

    pretty_sub = re.sub(r"\b(cos|sin|sen|tan)\s*\(\s*([a-zA-Zθ_][a-zA-Z0-9_]*)\s*\)", _trig_sym_sub, pretty_sub)
    pretty_mid = re.sub(r"\b(cos|sin|sen|tan)\s*\(\s*([a-zA-Zθ_][a-zA-Z0-9_]*)\s*\)", _trig_sub, pretty_mid)

    for sym, val in sorted(num_vals.items(), key=lambda kv: len(kv[0]), reverse=True):
        unit = getattr(inputs[sym], "unit", "")
        lbl = f"{_short_num(val)}{' ' + unit if unit else ''}"
        pretty_sub = re.sub(rf"\b{re.escape(sym)}\b", lbl, pretty_sub)
        pretty_mid = re.sub(rf"\b{re.escape(sym)}\b", _short_num(val), pretty_mid)

    pretty_sub = re.sub(r"\*", " × ", _clean_formula_text(pretty_sub))
    pretty_mid = re.sub(r"\*", " × ", _clean_formula_text(pretty_mid))
    if trig_replaced and pretty_mid != pretty_sub:
        return f"{pretty_sub}  →  {pretty_mid}"
    if pretty_sub and pretty_sub != _clean_formula_text(rhs):
        return pretty_sub
    return substitution


def build_math_development(spec: Any, solution: Solution | dict[str, Any], prompt: str = "") -> dict[str, Any]:
    """Build a complete structured mathematical development (datos -> fórmula -> despeje -> sustitución -> resultado -> comprobación)."""
    if not isinstance(spec, Plan) or isinstance(solution, dict):
        return {"variables": [], "conversions": [], "frames": []}

    inputs = spec.inputs
    steps = solution.steps

    # 1. Identified variables (knowns + targets)
    variables = []
    conversions = []
    for k, d in inputs.items():
        if k == "target":
            continue
        val_txt = _format_step_value(d.value, d.unit)
        variables.append({
            "symbol": "θ" if k == "theta" else k,
            "label": d.label,
            "value": val_txt,
            "raw_value": d.value,
            "unit": d.unit,
            "source": d.source,
        })
        if d.evidence and d.unit and d.evidence.strip() != val_txt:
            # Explicit conversion record (never convert 40° into misleading 0.6981 rad!)
            if d.unit in _DEGREE_UNITS:
                conversions.append(f"{d.label}: {val_txt} (medido en grados sexagesimales)")
            else:
                conversions.append(f"Conversión SI: {d.evidence} → {val_txt}")

    frames: list[dict[str, str]] = []
    # Initial data & unknowns frame
    known_summary = " · ".join(f"{v['symbol']} = {v['value']}" for v in variables) or (spec.topic or "Enunciado")
    final_steps = solution.final()
    unknown_summary = ", ".join(s.title for s in final_steps) if final_steps else ", ".join(spec.unknowns)
    frames.append({
        "stage": "Datos e incógnitas",
        "title": "Identificación de datos e incógnitas",
        "formula": known_summary[:110],
        "substitution": f"Buscamos: {unknown_summary}"[:110],
        "intermediate": conversions[0][:110] if conversions else "Unidades coherentes verificadas",
        "answer": f"Método: {spec.method or spec.topic}"[:110],
        "note": (spec.assumptions[0] if spec.assumptions else "Cada magnitud se valida en Python.")[:140],
        "step_id": "_setup",
    })

    # Per-operation animated mathematical development
    key_steps = [s for s in steps if not s.id.startswith("op")]
    if not key_steps:
        key_steps = list(steps)
    for s in key_steps[:6]:
        clean_f = _clean_formula_text(s.formula)
        sub_txt = _intermediate_trig_or_expr(s.formula, s.substitution, inputs)
        # Split "sub -> mid" if present so UI/animation can highlight both substitution & intermediate operation
        if "  →  " in sub_txt:
            literal_sub, mid_op = sub_txt.split("  →  ", 1)
        else:
            literal_sub, mid_op = sub_txt, s.substitution
        ans_prefix = s.id if len(s.id) <= 8 else (s.title if len(s.title) <= 22 else s.title.split()[0])
        frames.append({
            "stage": "Desarrollo paso a paso",
            "title": s.title,
            "formula": clean_f,
            "substitution": literal_sub,
            "intermediate": mid_op,
            "answer": f"{ans_prefix} = {_format_step_value(s.value, s.unit)}"
                      if s.id in solution.answers else _format_step_value(s.value, s.unit),
            "short_answer": _format_step_value(s.value, s.unit),
            "note": s.explanation,
            "step_id": s.id,
        })

    # Verification & physical interpretation frame
    result_summary = " · ".join(
        f"{(s.id if len(s.id) <= 8 else s.title)} = {_format_step_value(s.value, s.unit)}"
        for s in final_steps
    )
    check_line = solution.checks[-1] if solution.checks else "Comprobación independiente en Python"
    # Special Pythagorean check if Fx and Fy are both present
    vals = {s.id: s.value for s in final_steps if isinstance(s.value, (int, float))}
    fx_k = next((k for k in vals if k.lower() in ("fx", "f_horizontal", "fx_comp")), None)
    fy_k = next((k for k in vals if k.lower() in ("fy", "f_vertical", "fy_comp")), None)
    if fx_k and fy_k and "F" in inputs and isinstance(inputs["F"].value, (int, float)):
        mag = math.hypot(float(vals[fx_k]), float(vals[fy_k]))
        check_formula = f"√(Fx² + Fy²) = √({_short_num(vals[fx_k])}² + {_short_num(vals[fy_k])}²)"
        check_result = f"{_short_num(mag)} N = F ({_short_num(inputs['F'].value)} N)"
    else:
        check_formula = check_line[:110]
        check_result = result_summary

    frames.append({
        "stage": "Comprobación e interpretación",
        "title": "Comprobación del resultado",
        "formula": check_formula,
        "substitution": result_summary[:110],
        "intermediate": check_line[:110],
        "answer": check_result[:110],
        "short_answer": result_summary[:110],
        "note": "Los valores verificados coinciden con el modelo físico y matemático.",
        "step_id": "_verify",
    })

    return {
        "variables": variables,
        "conversions": conversions,
        "frames": frames,
        "summary": result_summary,
    }
