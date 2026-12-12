"""Comprobaciones independientes para tiro parabólico ideal en unidades SI."""

from dataclasses import asdict
from math import atan2, degrees, hypot, isclose, isfinite, radians, sin

UNITS = {
    "vx": "m/s", "vy0": "m/s", "t_apex": "s", "h_max": "m",
    "t_flight": "s", "range": "m", "impact_speed": "m/s", "impact_angle_deg": "°",
}
# Exponentes de longitud y tiempo. El ángulo es adimensional.
DIMENSIONS = {"m": (1, 0), "s": (0, 1), "m/s": (1, -1), "m/s²": (1, -2), "°": (0, 0)}


class VerificationError(ValueError):
    pass


def product(*terms):
    return tuple(sum(powers) for powers in zip(*terms))


def require(condition, explanation):
    if not condition:
        raise VerificationError(explanation)


def close(left, right, *, scale=1):
    return isclose(left, right, rel_tol=1e-8, abs_tol=1e-10 * max(1, scale))


def verify(problem, solution):
    """Valida residuos, dimensiones, energía y trayectoria antes del redondeo."""
    problem.validate()
    require(solution["kind"] == "projectile" and solution["inputs"] == asdict(problem), "Datos del solver incorrectos")
    results = solution["results"]
    require(results.keys() == UNITS.keys() and all(isfinite(value) for value in results.values()), "Resultados incompletos")
    steps = solution["steps"]
    step_keys = set(UNITS)
    require(len(steps) == len(step_keys) and {step["id"] for step in steps} == step_keys, "Ecuaciones incompletas")
    for step in steps:
        require(step["unit"] == UNITS[step["id"]] and step["value"] == results[step["id"]],
                "Una ecuación reporta otra unidad o valor")

    d = {key: DIMENSIONS[unit] for key, unit in UNITS.items()}
    length, velocity, acceleration = DIMENSIONS["m"], DIMENSIONS["m/s"], DIMENSIONS["m/s²"]
    # x=vx*t, y=h0+vy*t-g*t*t/2, vy(t)=vy0-g*t y energía por unidad de masa.
    require(product(d["vx"], d["t_flight"]) == d["range"] == length
            and product(d["vy0"], d["t_flight"]) == product(acceleration, d["t_flight"], d["t_flight"])
            == d["h_max"] == length
            and product(acceleration, d["t_apex"]) == velocity
            and product(d["impact_speed"], d["impact_speed"]) == product(acceleration, length)
            and d["impact_angle_deg"] == (0, 0), "Inconsistencia dimensional")

    vx, vy = results["vx"], results["vy0"]
    apex, flight = results["t_apex"], results["t_flight"]
    height, distance = results["h_max"], results["range"]
    impact = results["impact_speed"]
    g, h0 = problem.g, problem.h0
    require(vx > 0 and vy > 0 and 0 < apex < flight and height >= h0 and distance > 0
            and impact > 0 and 0 < results["impact_angle_deg"] <= 90, "Resultado fuera del rango físico")
    require(close(hypot(vx, vy), problem.v0) and close(vy / problem.v0, sin(radians(problem.angle_deg))),
            "Las componentes no corresponden al lanzamiento")

    def altitude(time):
        return h0 + time * (vy - .5 * g * time)

    require(close(vy, g * apex) and close(altitude(apex), height), "La altura máxima o el punto más alto no coinciden")
    require(close(altitude(flight), 0, scale=height) and close(distance, vx * flight),
            "El aterrizaje o el alcance no cumplen las ecuaciones")
    final_vy = vy - g * flight
    require(final_vy < 0 and close(impact, hypot(vx, final_vy))
            and close(impact ** 2, problem.v0 ** 2 + 2 * g * h0)
            and close(results["impact_angle_deg"], degrees(atan2(-final_vy, vx))),
            "El impacto no conserva la energía o no coincide con la velocidad final")
    if h0 == 0:
        require(close(flight, 2 * apex) and close(final_vy, -vy), "La trayectoria no cumple la simetría del vuelo")

    samples = solution["trajectory"]
    require(len(samples) >= 2 and close(samples[0]["t"], 0) and close(samples[-1]["t"], flight),
            "La trayectoria no cubre todo el vuelo")
    previous = -1.0
    for sample in samples:
        t, x, y = sample["t"], sample["x"], sample["y"]
        require(previous < t and (t <= flight or close(t, flight)) and close(x, vx * t, scale=distance)
                and y >= 0 and close(y, max(0, altitude(t)), scale=height), "La trayectoria contiene una muestra inválida")
        previous = t

    return {"status": "verified", "checks": ["datos y unidades", "rangos físicos", "ecuaciones de vuelo",
            "energía y ángulo de impacto", "simetría cuando aplica", "trayectoria muestreada"]}
