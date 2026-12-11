"""Recepción del problema: texto libre en español -> ProjectileProblem (extracción por reglas, sin LLM)."""
from __future__ import annotations

import re

from .solver import ProjectileProblem

_NUM = r"(?<![\w.,+\-−])([+\-−]?\d+(?:[.,]\d+)?)"


def _f(s: str) -> float:
    return float(s.replace(",", ".").replace("−", "-"))


class ProblemParseError(ValueError):
    pass


def parse_problem(text: str) -> ProjectileProblem:
    t = " ".join(text.split())
    v = re.search(_NUM + r"\s*(?:m/s(?![\w^])|metros por segundo(?!\w|\s+al cuadrado)|m\s*s-1(?!\d))", t, re.I)
    ang = re.search(_NUM + r"\s*(?:°|º|grados\b)", t, re.I)
    if not v:
        raise ProblemParseError("No encuentro la velocidad inicial (ej. «20 m/s»).")
    if not ang:
        raise ProblemParseError("No encuentro el ángulo (ej. «40°» o «40 grados»).")
    h = re.search(r"(?:altura(?: inicial)? de|desde (?:una )?(?:altura|azotea|terraza|torre|acantilado)[^0-9+\-−]{0,20})\s*" + _NUM + r"\s*(?:m\b|metros)", t, re.I)
    g = re.search(r"g\s*=\s*" + _NUM, t, re.I)
    obj = "balón"
    for cand in ("balón", "pelota", "piedra", "proyectil", "flecha", "bala", "cohete"):
        if cand in t.lower():
            obj = cand
            break
    return ProjectileProblem(v0=_f(v.group(1)), angle_deg=_f(ang.group(1)), h0=_f(h.group(1)) if h else 0.0,
                             g=_f(g.group(1)) if g else 9.8, object_name=obj)
