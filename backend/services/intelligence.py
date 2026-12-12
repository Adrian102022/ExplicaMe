import math
import re

from backend.schemas.intelligence import Clarification, Extraction, Given, ProblemSpec
from backend.services import openrouter
from explicame.solver import ProjectileProblem, solve
from explicame.verification import verify
from backend.services.timeline import step

NUMBER = r"[+\-−]?\d+(?:[.,]\d+)?"
LEFT = r"(?<![\w.,+\-−])"
RIGHT = r"(?![\w²^/])(?!\s+(?:al cuadrado|por segundo|por hora))"
UNITS = {
    "speed": {
        r"m/s|metros? por segundo|m\s*s-1": 1,
        r"km/h|kilómetros? por hora": 1 / 3.6,
        r"cm/s|centímetros? por segundo": .01,
    },
    "angle": {r"°|º|grados?": 1, r"rad|radian(?:es)?": 180 / math.pi},
    "height": {r"m|metros?": 1, r"cm|centímetros?": .01, r"km|kilómetros?": 1000},
    "gravity": {r"m/s(?:²|\^2|2)|metros? por segundo al cuadrado": 1,
                r"cm/s(?:²|\^2|2)|centímetros? por segundo al cuadrado": .01},
}
QUESTIONS = {
    "speed": ("¿Con qué velocidad inicial se lanza el objeto?", "m/s"),
    "angle": ("¿Con qué ángulo sobre la horizontal se lanza?", "°"),
    "height": ("¿A qué altura sobre el suelo se lanza?", "m"),
    "gravity": ("¿Qué valor de gravedad hay que usar?", "m/s²"),
}
LIMITS = {
    "speed": (lambda x: 0 < x <= 1000, "La velocidad inicial debe ser mayor que 0 y de hasta 1,000 m/s."),
    "angle": (lambda x: 0 < x < 90, "El ángulo sobre la horizontal debe ser mayor que 0° y menor que 90°."),
    "height": (lambda x: 0 <= x <= 10000, "La altura inicial debe estar entre 0 y 10,000 m."),
    "gravity": (lambda x: 0 < x < 100, "La gravedad debe ser mayor que 0 y menor que 100 m/s²."),
}
DEFAULT_UNKNOWNS = ["t_flight", "h_max", "range"]
OBJECTS = ("pelota", "piedra", "balón", "flecha", "bala", "cohete", "proyectil")


def value_of(raw):
    return float(raw.replace("−", "-").replace(",", "."))


def unit_expression(field):
    return "|".join(UNITS[field])


def check_value(field, value):
    check, message = LIMITS[field]
    if not math.isfinite(value) or not check(value):
        raise openrouter.InterpretationError(message)


def parse_quantity(field, text, source, *, implicit=False):
    match = re.fullmatch(fr"({NUMBER})\s*({unit_expression(field)})", text, re.IGNORECASE)
    if match:
        raw, unit = match.groups()
        factor = next(factor for expr, factor in UNITS[field].items() if re.fullmatch(expr, unit, re.IGNORECASE))
    elif implicit and re.fullmatch(NUMBER, text):
        raw, factor = text, 1
    else:
        raise openrouter.InterpretationError(f"Escribe un valor con su unidad, por ejemplo 10 {QUESTIONS[field][1]}.")
    value = value_of(raw) * factor
    check_value(field, value)
    return Given(value=value, unit=QUESTIONS[field][1], source=source, evidence=text)


def locate(text, field, prefix=""):
    # The suffix excludes squared units from the speed matcher and attached words.
    match = re.search(prefix + fr"({LEFT}{NUMBER}\s*(?:{unit_expression(field)}))" + RIGHT, text, re.I)
    return match.group(1) if match else None


def extract_local(text):
    speed = locate(text, "speed")
    angle = locate(text, "angle")
    height = locate(text, "height", r"(?:altura(?: inicial)? de|desde (?:una )?(?:altura|azotea|terraza|torre|acantilado)[^0-9+\-−]{0,20}|h0\s*=)\s*")
    gravity = locate(text, "gravity")
    projectile = (speed is not None and angle is not None) or re.search(
        r"\b(?:tiro parabólico|proyectil|lanz\w*|dispar\w*|pelota|balón)\b", text, re.I
    )
    incompatible = re.search(r"\b(?:con (?:roce|rozamiento|resistencia del aire|arrastre|viento)|caída libre|tiro vertical|tiro horizontal)\b", text, re.I)
    names = {"t_flight": r"tiempo (?:de vuelo|en (?:caer|aterrizar))|cuánto tarda en caer",
             "h_max": r"altura máxima|punto más alto",
             "range": r"alcance|distancia horizontal|distancia llega|hasta dónde",
             "vx": r"componente horizontal|velocidad horizontal",
             "vy0": r"componente vertical inicial|velocidad vertical inicial",
             "t_apex": r"tiempo (?:hasta|en llegar a) (?:la altura máxima|el punto más alto)",
             "impact_speed": r"(?:rapidez|velocidad) (?:de impacto|al (?:aterrizar|impactar))",
             "impact_angle_deg": r"ángulo (?:de impacto|al (?:aterrizar|impactar))"}
    supported = projectile and not incompatible
    return Extraction(
        phenomenon="projectile" if supported else "unsupported",
        tool="solve_projectile" if supported else "none",
        speed=speed, angle=angle, height=height, gravity=gravity,
        elevated=bool(re.search(r"desde (?:una |la |un |el )?(?:altura|torre|azotea|terraza|acantilado|edificio|plataforma)\b", text, re.I)),
        custom_gravity=bool(re.search(r"\ben (?:la luna|mercurio|venus|marte|júpiter|saturno|urano|neptuno|otro planeta)\b", text, re.I)),
        unknowns=[name for name, pattern in names.items() if re.search(pattern, text, re.I)],
        object_name=next((name for name in OBJECTS if re.search(fr"\b{name}\b", text, re.I)), "balón"),
    )


def checked_quote(field, quote, text, interpreter):
    if quote is None:
        return None
    quote = " ".join(quote.split())
    if not re.search(LEFT + re.escape(quote) + RIGHT, text, re.I):
        raise openrouter.InterpretationError("La interpretación incluyó un dato que no puedo localizar en el enunciado.")
    try:
        return parse_quantity(field, quote, "enunciado")
    except openrouter.InterpretationError:
        if interpreter == "openrouter" and not re.fullmatch(fr"{NUMBER}\s*(?:{unit_expression(field)})", quote, re.I):
            raise openrouter.InterpretationError("La interpretación devolvió una magnitud con unidades incompatibles.") from None
        raise


def interpret(prompt, *, use_provider=True):
    text = " ".join(prompt.split())
    if re.search(fr"{NUMBER}\s*(?:{unit_expression('angle')})\s*(?:medid[oa]\s+)?"
                 r"(?:bajo la horizontal|(?:por )?debajo de la horizontal|"
                 r"(?:con (?:respecto a )?|desde|respecto (?:a|de)) la vertical)\b", text, re.I):
        raise openrouter.InterpretationError("Para esta explicación, indica un ángulo de lanzamiento por encima de la horizontal.")
    config = openrouter.configuration() if use_provider else None
    interpreter = "openrouter" if config else "local"
    metadata = {}
    extraction = openrouter.request_extraction(text, *config, metadata=metadata) if config else extract_local(text)
    if extraction.phenomenon != "projectile":
        raise openrouter.InterpretationError("Por ahora puedo explicar el tiro parabólico sin resistencia del aire.")
    fields = {field: checked_quote(field, getattr(extraction, field), text, interpreter) for field in QUESTIONS}
    if config:
        # Do not silently assume ground level or Earth gravity if the model missed contrary evidence.
        evidence = extract_local(text)
        if ((fields["height"] is None and not extraction.elevated and (evidence.height or evidence.elevated))
                or (fields["gravity"] is None and not extraction.custom_gravity
                    and (evidence.gravity or evidence.custom_gravity))):
            raise openrouter.InterpretationError(
                "OpenRouter omitió información sobre la altura inicial o la gravedad. Revisa el enunciado."
            )
    if fields["gravity"] is None:
        # Preserve the local convention "g = 9,8" from existing projects.
        gravity = re.search(fr"\bg\s*=\s*({NUMBER})(?![\w.,])(?:\s*[,.;!?]|\s*$)", text, re.I)
        if gravity:
            fields["gravity"] = parse_quantity("gravity", gravity.group(1), "enunciado", implicit=True)
    if fields["height"] is None and not extraction.elevated:
        fields["height"] = Given(value=0, unit="m", source="supuesto")
    if fields["gravity"] is None and not extraction.custom_gravity:
        fields["gravity"] = Given(value=9.8, unit="m/s²", source="supuesto")
    assumptions = ["Sin resistencia del aire ni propulsión.", "Gravedad constante durante el vuelo.",
                   "Suelo horizontal a altura cero."]
    if fields["height"] and fields["height"].source == "supuesto":
        assumptions.append("El lanzamiento comienza a nivel del suelo.")
    if fields["gravity"] and fields["gravity"].source == "supuesto":
        assumptions.append("Se utiliza gravedad terrestre de 9.8 m/s².")
    return ProblemSpec(interpreter=interpreter, interpreter_model=metadata.get("model"),
                       tool=extraction.tool, **fields, object_name=extraction.object_name,
                       unknowns=list(dict.fromkeys(extraction.unknowns or DEFAULT_UNKNOWNS)), assumptions=assumptions)


def next_question(spec):
    for field, (question, unit) in QUESTIONS.items():
        if getattr(spec, field) is None:
            return Clarification(field=field, question=question, unit=unit)
    return None


def apply_reply(spec, field, answer):
    question = next_question(spec)
    if question is None or question.field != field:
        return None
    given = parse_quantity(field, " ".join(answer.split()), "aclaración", implicit=True)
    return spec.model_copy(update={field: given})


def calculate(spec):
    if next_question(spec):
        raise ValueError("Faltan datos indispensables.")
    for field, (_, unit) in QUESTIONS.items():
        given = getattr(spec, field)
        if given.unit != unit:
            raise ValueError("Una magnitud tiene unidades incompatibles.")
        check_value(field, given.value)
    # Explicit dispatch keeps provider output away from import names or executable identifiers.
    if spec.phenomenon != "projectile" or spec.tool != "solve_projectile":
        raise ValueError("El fenómeno no tiene un solver permitido.")
    problem = ProjectileProblem(spec.speed.value, spec.angle.value, spec.height.value, spec.gravity.value, spec.object_name)
    # Same calls as solve_verified, timed separately for the production view.
    with step("solve") as info:
        solution = solve(problem, full_precision=True)
        info.update(equations=len(solution["steps"]), answers=[
            f"{s['title']} = {s['value']:.4g} {s['unit']}".strip() for s in solution["steps"] if s["id"] in spec.unknowns])
    with step("verify") as info:
        report = verify(problem, solution)
        info.update(status=report["status"], checks=len(report.get("checks", [])))
    return solution, report


def solve_verified(problem: ProjectileProblem):
    solution = solve(problem, full_precision=True)
    report = verify(problem, solution)
    return solution, report
