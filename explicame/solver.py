"""Solución calculada (determinista, sin LLM) de movimiento de proyectiles. Fuente de verdad numérica."""
from __future__ import annotations

import math
from dataclasses import dataclass, asdict


@dataclass(frozen=True)
class ProjectileProblem:
    v0: float            # m/s
    angle_deg: float     # grados sobre la horizontal
    h0: float = 0.0      # m, altura de lanzamiento
    g: float = 9.8       # m/s^2
    object_name: str = "balón"

    def validate(self) -> None:
        if not (0 < self.v0 <= 1000):
            raise ValueError("v0 debe estar entre 0 y 1000 m/s")
        if not (0 < self.angle_deg < 90):
            raise ValueError("el ángulo debe estar entre 0° y 90° (exclusivos)")
        if not (0 <= self.h0 <= 10000):
            raise ValueError("h0 debe estar entre 0 y 10000 m")
        if not (0 < self.g < 100):
            raise ValueError("g debe ser positiva")


def _step(id_, title, formula, substitution, value, unit):
    return {"id": id_, "title": title, "formula": formula, "substitution": substitution,
            "value": value, "unit": unit}


def solve(p: ProjectileProblem, samples: int = 60, *, full_precision: bool = False) -> dict:
    """Devuelve la solución estructurada: pasos con fórmula, sustitución, valor y unidad, más trayectoria."""
    p.validate()
    a = math.radians(p.angle_deg)
    vx = p.v0 * math.cos(a)
    vy = p.v0 * math.sin(a)
    t_apex = vy / p.g
    h_max = p.h0 + vy ** 2 / (2 * p.g)
    t_flight = (vy + math.sqrt(vy ** 2 + 2 * p.g * p.h0)) / p.g
    rng = vx * t_flight
    vy_end = vy - p.g * t_flight
    v_end = math.hypot(vx, vy_end)
    impact_angle = math.degrees(math.atan2(-vy_end, vx))
    def r(value, decimals=2):
        return value if full_precision else round(value, decimals)
    steps = [
        _step("vx", "Componente horizontal", "vx = v0·cos(θ)", f"{p.v0:g}·cos({p.angle_deg:g}°)", r(vx), "m/s"),
        _step("vy0" if full_precision else "vy", "Componente vertical inicial", "vy0 = v0·sin(θ)", f"{p.v0:g}·sin({p.angle_deg:g}°)", r(vy), "m/s"),
        _step("t_apex", "Tiempo hasta el punto más alto", "t↑ = vy0 / g", f"{vy:.2f} / {p.g:g}", r(t_apex), "s"),
        _step("h_max", "Altura máxima", "h = h0 + vy0² / (2g)", f"{p.h0:g} + {vy:.2f}² / (2·{p.g:g})", r(h_max), "m"),
        _step("t_flight", "Tiempo de vuelo", "h0 + vy0·t − ½gt² = 0", f"t = (vy0 + √(vy0² + 2g·h0)) / g", r(t_flight), "s"),
        _step("range", "Alcance horizontal", "x = vx·t", f"{vx:.2f}·{t_flight:.2f}", r(rng), "m"),
    ]
    if full_precision:
        steps.extend((
            _step("impact_speed", "Rapidez al aterrizar", "v = √(vx² + (vy0 − g·t)²)",
                  f"√({vx:.4g}² + ({vy:.4g} − {p.g:g}·{t_flight:.4g})²)", v_end, "m/s"),
            _step("impact_angle_deg", "Ángulo de impacto bajo la horizontal", "φ = atan2(−vy(t), vx)",
                  f"atan2({-vy_end:.4g}, {vx:.4g})", impact_angle, "°"),
        ))
    n = max(2, samples)
    traj = [{"t": r(t_flight * i / (n - 1), 4), "x": r(vx * t_flight * i / (n - 1), 3),
             "y": r(max(0.0, p.h0 + vy * (t_flight * i / (n - 1)) - 0.5 * p.g * (t_flight * i / (n - 1)) ** 2), 3)}
            for i in range(n)]
    return {
        "kind": "projectile",
        "inputs": asdict(p),
        "assumptions": ["sin resistencia del aire", "g constante", "suelo horizontal a y = 0"],
        "steps": steps,
        "results": {"vx": r(vx), "vy0": r(vy), "t_apex": r(t_apex), "h_max": r(h_max), "t_flight": r(t_flight),
                    "range": r(rng), "impact_speed": r(v_end), "impact_angle_deg": r(impact_angle, 1)},
        "trajectory": traj,
    }
