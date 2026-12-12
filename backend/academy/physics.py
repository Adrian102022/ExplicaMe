"""SI measurements and checked, forward-only physics tools."""
import math
import re
from dataclasses import dataclass
from backend.services.openrouter import InterpretationError
from .contracts import Datum, Solution, Tool, check, display, step


@dataclass(frozen=True)
class Quantity:
    label: str
    unit: str
    units: dict[str, float]
    limit: float


QUANTITIES = {
    "speed": Quantity("Rapidez", "m/s", {r"m/s|metros? por segundo|meters? per second": 1, "km/h": 1/3.6, "cm/s": .01}, 1e5),
    "time": Quantity("Tiempo", "s", {r"s|segundos?|seconds?": 1, "min|minutos?": 60, "h|horas?": 3600}, 1e7),
    "height": Quantity("Altura de salida", "m", {"m|metros?|meters?|metres?": 1, "cm": .01, "km": 1000}, 1e6),
    "gravity": Quantity("Gravedad", "m/s²", {r"m/s(?:²|\^2|2)|metros? por segundo al cuadrado": 1}, 1e3),
    "mass": Quantity("Masa", "kg", {"kg|kilogramos?": 1, "g|gramos?": .001}, 1e8),
    "current": Quantity("Corriente", "A", {"A|amperios?": 1, "mA": .001}, 1e6),
    "resistance": Quantity("Resistencia", "Ω", {"Ω|ohms?|ohmios?": 1, "kΩ": 1000}, 1e9),
}
QUANTITIES["acceleration"] = Quantity("Aceleración", "m/s²", QUANTITIES["gravity"].units, 1e6)


def quantity(name, text, reply=False):
    q = QUANTITIES[name]
    # Avoid reading "s" in m/s and "m" in m/s² as standalone values.
    pattern = (r"(?<![\w.,+\-−])([+\-−]?\d+(?:[.,]\d+)?)\s*(" + "|".join(q.units)
               + r")(?![\w²^/])(?!\s+(?:al cuadrado|por segundo|per second))")
    matches = list(re.finditer(pattern, text, re.I))
    if len(matches) > 1:
        raise InterpretationError(f"Hay varios valores para {q.label.lower()}. Indica uno por problema.")
    if not matches:
        if not reply:
            return None
        if not re.fullmatch(r"\d+(?:[.,]\d+)?", text):
            raise InterpretationError(f"Indica {q.label.lower()} en {q.unit}.")
        value = float(text.replace(",", "."))
    else:
        raw, unit = matches[0].groups()
        if reply and matches[0].group() != text:
            raise InterpretationError("Escribe solo el valor y su unidad.")
        factor = next(v for k, v in q.units.items() if re.fullmatch(k, unit, re.I))
        value = float(raw.replace(",", ".").replace("−", "-")) * factor
    if not 0 < value <= q.limit:
        raise InterpretationError(f"{q.label} debe ser positiva y no superar {q.limit:g} {q.unit}.")
    return Datum(label=q.label, unit=q.unit, value=value, source="aclaración" if reply else "enunciado",
                 evidence=matches[0].group() if matches else text)


def read(tool, text):
    if re.search(r"con (?:viento|resistencia del aire|rozamiento|fricción|arrastre)|with (?:wind|air resistance)", text, re.I):
        raise InterpretationError("Este cálculo no incluye rozamiento, viento ni resistencia del aire.")
    keys = list(tool.required)
    if tool.key == "horizontal_time":
        keys.append("height")
    if tool.key.startswith("horizontal"):
        if re.search(r"(?<![\d.])(?:[1-9]\d*(?:[.,]\d+)?|0[.,]\d+)\s*(?:°|grados?)", text, re.I):
            raise InterpretationError("El lanzamiento horizontal requiere una dirección inicial horizontal.")
        if re.search(r"\bg\s*=\s*[\d.,]+(?![\d.,])", text, re.I) and not quantity("gravity", text):
            raise InterpretationError("Indica la gravedad junto con su unidad, por ejemplo 9.8 m/s².")
    values = {k: v for k in keys if (v := quantity(k, text))}
    if "gravity" in keys and "gravity" not in values and not re.search(
            r"\b(luna|marte|moon|mars|planeta|venus|mercurio|júpiter|saturno|urano|neptuno)\b", text, re.I):
        values["gravity"] = Datum(label="Gravedad", value=9.8, unit="m/s²", source="supuesto")
    return values


def solve(tool, inputs):
    for k, d in inputs.items():
        q = QUANTITIES[k]
        check(d.unit == q.unit and isinstance(d.value, float) and 0 < d.value <= q.limit)
    values = {k: d.value for k, d in inputs.items()}
    if tool.key.startswith("horizontal"):
        return horizontal(tool, values)
    a, b = (values[k] for k in tool.required)
    first, second = (inputs[k] for k in tool.required)
    result = a*b
    steps = []
    if tool.key == "energy":
        square = b*b
        steps.append(step("v2", "Cuadrado de la rapidez", "v² = v · v", f"{b:g} × {b:g}",
                          "La energía depende del cuadrado de la rapidez.", square, "m²/s²"))
        result = a*square/2
        check(math.isclose(math.sqrt(2*result/a), b))
        formula, unit, sub = "E = mv² / 2", "J", f"{a:g} × {square:g} / 2"
    else:
        formula, unit = {"force": ("F = m · a", "N"), "uniform": ("d = v · t", "m"),
                         "ohm": ("V = I · R", "V")}[tool.key]
        check(math.isclose(result/a, b) and math.isclose(result/b, a))
        sub = f"{a:g} × {b:g}"
    steps.insert(0, step("si", "Datos en el sistema internacional", f"{first.label} · {second.label}",
                         f"{first.unit}, {second.unit}", "Usa unidades compatibles antes de sustituir.",
                         f"{display(a, first.unit)} y {display(b, second.unit)}"))
    steps.append(step(tool.targets[0], tool.title, formula, sub, tool.principle, result, unit))
    return Solution(steps=steps, answers={tool.targets[0]: result}, exact=False,
                    checks=["Unidades y dominio de las magnitudes", "Recuperación de los datos mediante la operación inversa"])


def horizontal(tool, values):
    v, g, h = values["speed"], values["gravity"], values.get("height")
    snapshot = tool.key == "horizontal_time"
    t = values["time"] if snapshot else math.sqrt(2*h/g)
    x, y, vy = v*t, .5*g*t*t, -g*t
    if h is not None and y > h and not math.isclose(y, h, rel_tol=1e-12):
        raise InterpretationError("La pelota ya habría tocado el suelo antes del instante solicitado.")
    speed = math.hypot(v, vy)
    check(math.isclose(y, -vy*t/2) and math.isclose(x/t, v))
    check(math.isclose(speed**2, v**2 + 2*g*y) and (snapshot or math.isclose(y, h)))
    steps = [step("vx", "Componente horizontal", "vₓ = v₀", f"v₀ = {v:g} m/s",
                  "La salida es horizontal. Al inicio la componente vertical vale cero.", v, "m/s")]
    if not snapshot:
        steps.append(step("flight", "Tiempo de vuelo", "t = √(2h/g)", f"√(2 × {h:g} / {g:g})",
                          "La caída termina cuando el descenso iguala la altura de salida.", t, "s"))
    steps.extend([
        step("x", "Distancia horizontal" if snapshot else "Alcance horizontal", "x = vₓ · t",
             f"{v:g} × {t:.9g}", "Multiplica la velocidad horizontal constante por el tiempo.", x, "m"),
        step("drop", "Descenso vertical", "d = g · t² / 2", f"{g:g} × {t:.9g}² / 2",
             "El descenso se mide desde el lanzamiento hacia abajo. Es una distancia positiva.", y, "m"),
        step("vy", "Velocidad vertical", "vᵧ = −g · t", f"−{g:g} × {t:.9g}",
             "El signo negativo indica que la pelota va hacia abajo.", vy, "m/s"),
        step("speed", "Rapidez en ese instante", "v = √(vₓ² + vᵧ²)", f"√({v:g}² + ({vy:.9g})²)",
             "Combina las componentes perpendiculares con el teorema de Pitágoras.", speed, "m/s")])
    return Solution(steps=steps, answers={s.id: s.value for s in steps if s.id in tool.targets}, exact=False,
                    checks=["Unidades SI y tiempo de observación", "Desplazamiento por velocidad media",
                            "Conservación de la energía por unidad de masa",
                            "Altura disponible" if h else "Resultado condicionado a que siga en el aire"])


def variant(tool, inputs, n):
    varied = {}
    for k, d in inputs.items():
        scale = 1 if k == "gravity" else (1 - n*.1 if k == "time" and tool.key == "horizontal_time" else 1+n*.1)
        if d.value*scale > QUANTITIES[k].limit:
            scale = 1-n*.1
        if k == "height" and tool.key == "horizontal_time":
            scale = 1
        varied[k] = Datum(label=d.label, unit=d.unit, value=float(f"{d.value*scale:.10g}"), source="ejercicio")
    facts = ", ".join(f"{d.label.lower()} de {display(d.value, d.unit)}" for d in varied.values())
    task = {"horizontal_time": "Halla el avance y el descenso en el instante indicado.",
            "horizontal_impact": "Halla el tiempo, el alcance y la velocidad al llegar al suelo."}
    return f"{tool.title} con {facts}. " + task.get(tool.key, "Calcula el resultado en unidades SI."), varied


def physics_tool(key, title, pattern, example, required, targets, hook, principle, mistake, assumptions):
    return Tool(key, "physics", title, example, pattern, targets, hook, principle, mistake,
                read, solve, variant, required, assumptions)


HORIZONTAL = r"horizontalmente|lanzamiento horizontal|tiro horizontal|velocidad (?:inicial )?horizontal|horizontally|horizontal (?:launch|velocity)|(?<![\d.,])0\s*°"
BALL = ("Salida horizontal sin resistencia del aire.", "Eje vertical positivo hacia arriba. Gravedad constante.")
TOOLS = (
    physics_tool("horizontal_time", "Lanzamiento horizontal en un instante", HORIZONTAL,
                 "Un lanzador arroja una pelota horizontalmente a 9 m/s desde un barranco. ¿Cuánto avanza y desciende a los 1.5 segundos?",
                 ("speed", "time", "gravity"), ("x", "drop"),
                 "¿Cuánto avanza la pelota mientras cae?",
                 "La pelota avanza a velocidad constante mientras la gravedad aumenta su velocidad hacia abajo.",
                 "El descenso se mide desde donde salió la pelota, aunque desconozcas la altura del barranco.", BALL),
    physics_tool("horizontal_impact", "Lanzamiento horizontal hasta el suelo", HORIZONTAL,
                 "Una pelota sale horizontalmente a 8 m/s desde una plataforma de 12 m. Calcula el tiempo de vuelo, el alcance y la velocidad final.",
                 ("speed", "height", "gravity"), ("flight", "x", "vx", "vy", "speed"),
                 "¿Cuándo tocará el suelo la pelota?",
                 "La altura determina cuánto dura la caída. La rapidez horizontal determina cuánto avanza la pelota durante ese tiempo.",
                 "La velocidad final tiene dirección. La rapidez solo mide la magnitud de ese vector.", BALL),
    physics_tool("energy", "Energía cinética", r"energía cinética|kinetic energy",
                 "Calcula la energía cinética de una masa de 3 kg que viaja a 4 m/s.",
                 ("mass", "speed"), ("energy",), "¿Por qué importa tanto la rapidez?",
                 "Multiplica la masa por el cuadrado de la rapidez y divide el producto entre dos.",
                 "Si duplicas la rapidez sin cambiar la masa, la energía se cuadruplica.", ("Movimiento traslacional clásico.",)),
    physics_tool("force", "Fuerza neta", r"\bfuerza\b|segunda ley de newton|\bforce\b",
                 "¿Qué fuerza neta acelera una masa de 5 kg a 3 m/s²?",
                 ("mass", "acceleration"), ("force",), "¿Qué fuerza cambia este movimiento?",
                 "Multiplica la masa por la aceleración para obtener la magnitud de la fuerza neta.",
                 "La fuerza neta reúne todas las fuerzas que actúan sobre el objeto.", ("Masa constante y aceleración positiva en un eje.",)),
    physics_tool("ohm", "Voltaje", r"\bvoltaje\b|tensión eléctrica|ley de ohm",
                 "Calcula el voltaje en una resistencia de 10 Ω con una corriente de 2 A.",
                 ("current", "resistance"), ("voltage",), "¿Qué voltaje necesita esta resistencia?",
                 "Multiplica la corriente en amperios por la resistencia en ohmios para obtener el voltaje.",
                 "Convierte los miliamperios a amperios antes de multiplicar.", ("Resistencia óhmica constante.",)),
    physics_tool("uniform", "Distancia con rapidez constante", r"\bmru\b|(?:velocidad|rapidez) constante|movimiento rectilíneo uniforme|distancia recorrida",
                 "¿Qué distancia recorre un ciclista a velocidad constante de 18 km/h durante 40 s?",
                 ("speed", "time"), ("distance",), "¿Hasta dónde llegará a este ritmo?",
                 "Multiplica la rapidez constante por el tiempo para obtener la distancia recorrida.",
                 "Si usas segundos, expresa primero la rapidez en metros por segundo.", ("Rapidez constante durante todo el intervalo.",)),
)
