"""Build a package from the verified solution, keeping all quantities in Python."""
from math import isclose, sqrt

from backend.schemas.education import (
    EducationalPackage, Exercise, Flashcard, Inputs, Question, Step, Theory, WorkedSolution, display,
)
from backend.services.intelligence import QUESTIONS, solve_verified
from backend.services.pedagogy import write_lesson
from backend.services.lesson_validation import CARD_TOPICS
from explicame.solver import ProjectileProblem
from explicame.verification import require
from backend.services.timeline import step


def worked(solution, targets, notes):
    inputs, results = solution["inputs"], solution["results"]
    # Use guard digits in substitutions. The solver's short video labels round intermediates.
    v, angle, g, h = (f"{inputs[k]:.9g}" for k in ("v0", "angle_deg", "g", "h0"))
    vx, vy, t = (f"{results[k]:.9g}" for k in ("vx", "vy0", "t_flight"))
    substitutions = {
        "vx": f"{v} · cos({angle}°)",
        "vy0": f"{v} · sin({angle}°)",
        "t_apex": f"{vy} / {g}",
        "h_max": f"{h} + {vy}² / (2 · {g})",
        "t_flight": f"({vy} + √({vy}² + 2 · {g} · {h})) / {g}",
        "range": f"{vx} · {t}",
        "impact_speed": f"√({vx}² + ({vy} − {g} · {t})²)",
        "impact_angle_deg": f"atan2({g} · {t} − {vy}, {vx})",
    }
    steps = []
    for raw in solution["steps"]:
        key = raw["id"]
        steps.append(Step(**(raw | {"substitution": substitutions[key]}),
                          explanation=getattr(notes, key), display=display(raw["value"], raw["unit"])))
    return WorkedSolution(steps=steps, answers={k: results[k] for k in targets})


def practice(spec, lesson):
    # Stay within the validated domain even for near-vertical or very fast launches.
    v, theta = spec.speed.value, spec.angle.value
    h, g = spec.height.value, spec.gravity.value
    factors = (.8, 1.1, .9, 1.2, .7) if v <= 1000 / 1.2 else (.8, .95, .9, .85, .7)
    offsets = (-10, 5, 12, -5, 8)
    start = "Sale desde el suelo" if not h else f"Sale desde una altura de {h} m"
    exercises = []
    for context, factor, offset in zip(lesson.practice, factors, offsets, strict=True):
        speed = float(f"{max(.1, v) * factor:.5g}")
        angle = round(min(76, max(12, theta)) + offset, 3)
        if angle == theta:
            angle += 1
        problem = ProjectileProblem(speed, angle, h, g, spec.object_name)
        solution, report = solve_verified(problem)
        require(report["status"] == "verified", "Ejercicio sin verificar")
        result = worked(solution, spec.unknowns, lesson.notes)
        targets = {step.id: step.title.lower() for step in result.steps}
        names = [("el " if k in {"t_apex", "t_flight", "range", "impact_angle_deg"} else "la ") + targets[k]
                 for k in spec.unknowns]
        requested = ", ".join(names[:-1]) + " y " + names[-1] if len(names) > 1 else names[0]
        statement = (
            f"{context} {start} con una rapidez de {speed:g} m/s y un ángulo de {angle:g}° "
            f"sobre la horizontal. Usa g = {g} m/s². "
            f"Calcula {requested}."
        )
        exercises.append(Exercise(statement=statement, given=Inputs(speed=speed, angle=angle, height=h, gravity=g),
                                  unknowns=spec.unknowns, solution=result))
    cases = {(e.given.speed, e.given.angle) for e in exercises}
    require(len(cases) == 5 and (v, theta) not in cases, "Ejercicios repetidos")
    return exercises


# Conceptual answer keys and distractors belong to the domain, outside the provider.
CONCEPTS = (
    ("básico", "Permanece constante.",
     ["Aumenta al subir.", "Cambia de signo en la cima.", "Disminuye al caer."],
     "La única aceleración es vertical. Nada cambia la componente horizontal de la velocidad."),
    ("básico", "La componente vertical de la velocidad.",
     ["La rapidez total.", "La aceleración gravitatoria.", "La componente horizontal de la velocidad."],
     "En la cima termina el ascenso y empieza la caída. El objeto sigue avanzando y la gravedad sigue actuando."),
    ("avanzado", "La bajada dura más que la subida.",
     ["La subida dura más que la bajada.", "Ambas duran lo mismo.", "El tiempo de bajada depende de la masa."],
     "Al volver a la altura de salida ya pasó tanto tiempo de bajada como de subida. Aún queda un tramo hasta el suelo."),
)


def question(prompt, difficulty, correct, distractors, explanation, position, quantity=None):
    options = list(distractors)
    options.insert(position, correct)
    return Question(prompt=prompt, difficulty=difficulty, options=options, correct_index=position,
                    explanation=explanation, quantity=quantity)


def quiz(spec, solution, lesson):
    items = []
    for i, (difficulty, answer, others, explanation) in enumerate(CONCEPTS):
        items.append(question(lesson.quiz[i], difficulty, answer, others, explanation, [1, 3, 0][i]))

    # Independent identities: ascent plus free fall from the vertex, and uniform horizontal motion.
    steps = {step.id: step for step in solution.steps}
    time = steps["t_apex"].value + sqrt(2 * steps["h_max"].value / spec.gravity.value)
    for key, expected, prompt, position in (
        ("t_flight", time, "¿Cuánto dura el vuelo del problema original?", 2),
        ("range", steps["vx"].value * time, "¿Cuál es el alcance horizontal del problema original?", 1),
    ):
        step = steps[key]
        wrong = [display(step.value * scale, step.unit) for scale in (.5, 1.5, 2, 3, 4, 5)]
        others = list(dict.fromkeys(x for x in wrong if x != step.display))[:3]
        item = question(prompt, "intermedio", step.display, others,
                        f"{step.explanation} {step.formula}. Resultado aproximado de {step.display}.", position, key)
        require(isclose(step.value, expected, rel_tol=1e-10) and item.options[item.correct_index] == step.display,
                "Clave numérica incorrecta")
        items.append(item)
    return items


def build_package(spec, solution, report, audience, problem, *, recovery_dir=None):
    require(report["status"] == "verified", "Solución sin verificar")
    normalized_fields = []
    with step("teach") as info:
        attempts = []
        info["calls"] = attempts
        lesson, provider, model, script = write_lesson(spec, audience, solution, problem,
                                                       normalized_fields=normalized_fields, attempts=attempts,
                                                       recovery_dir=recovery_dir)
        info.update(provider=provider, model=model, calls=attempts)
    with step("materials") as info:
        package = assemble(spec, solution, audience, lesson, provider, model, normalized_fields)
        info.update(exercises=len(package.exercises), quiz=len(package.quiz), cards=len(package.flashcards))
    return package, script


def assemble(spec, solution, audience, lesson, provider, model, normalized_fields):
    main = worked(solution, spec.unknowns, lesson.notes)
    theory = Theory(
        overview=lesson.overview,
        equations={"Avance horizontal": "x(t) = vx · t", "Altura": "y(t) = h₀ + vy₀ · t − ½g · t²",
                   "Velocidad vertical": "vy(t) = vy₀ − g · t"},
        variables={"v₀, θ": "Rapidez inicial (m/s) y ángulo sobre la horizontal (°).",
                   "vx, vy₀": "Componentes iniciales de la velocidad (m/s).",
                   "h₀, g": "Altura de salida (m) y magnitud de la gravedad (m/s²).",
                   "x, y, t": "Avance y altura (m) en el tiempo t (s), medido desde el lanzamiento.",
                   "vy(t)": "Velocidad vertical (m/s), positiva hacia arriba."},
        assumptions=spec.assumptions,
    )
    cards = [Flashcard(question=front, answer=getattr(lesson.notes, key))
             for front, key in zip(lesson.cards, CARD_TOPICS, strict=True)]
    return EducationalPackage(
        audience=audience, provider=provider, educator_model=model, solution=main, theory=theory,
        summary=lesson.summary, normalized_fields=normalized_fields,
        input_units={key: unit for key, (_, unit) in QUESTIONS.items()},
        exercises=practice(spec, lesson), quiz=quiz(spec, main, lesson), flashcards=cards,
    )
