"""Shared teaching and assessment layer for version two packages."""
import os

from backend.schemas.education import Flashcard, Theory
from backend.services import openrouter
from .contracts import Assessment, Practice, StudyPackage, check
from .coordinator import LEVELS
from .studio import lesson_script
from backend.services.teaching import redact
from backend.services.timeline import step


def teach(spec, tool, solution, prompt, attempts, *, recovery_dir=None, recover_from=None):
    local = {"hook": tool.hook, "concept": tool.principle, "hint": tool.mistake,
             "takeaway": f"{solution.final()[-1].title}. {solution.final()[-1].explanation}"}
    mode = os.getenv("EXPLICAME_EDUCATOR", "local").strip().lower()
    if mode == "openrouter" or recover_from is not None:
        try:
            context = {"problem": prompt, "topic": spec.topic or tool.title, "level": LEVELS[spec.level],
                       "assumptions": spec.assumptions,
                       "verified": {"answers": solution.answers,
                                    "steps": [dict(id=s.id, quantity=s.title, formula=s.formula, value=s.display)
                                              for s in solution.steps[:5]]}}
            target_datum = spec.inputs.get("target")
            verification = {
                "tool": spec.tool,
                "inputs": spec.inputs,
                "steps": solution.steps,
                "target": target_datum.value if target_datum else None,
                "constants": (spec.strategy or {}).get("constants", []) if spec.tool == "general_solver" else [],
            }

            def validate(copy, adjusted):
                return copy, adjusted, lesson_script(spec, tool, solution, copy)

            (copy, adjusted, script), model = redact(
                context, "learning_lesson", validate, attempts,
                verification=verification, recovery_dir=recovery_dir, recover_from=recover_from,
            )
            return copy, "openrouter", model, adjusted, script
        except (ValueError, openrouter.InterpretationError):
            if os.getenv("EXPLICAME_STRICT_REMOTE") == "1":
                raise openrouter.InterpretationError("El redactor remoto no entregó contenido válido para este problema.") from None
    provider = "local" if mode == "local" else "local_fallback"
    return local, provider, None, [], lesson_script(spec, tool, solution, local)


def build_study(spec, tool, result, prompt, *, recovery_dir=None):
    with step("teach") as info:
        attempts = []
        info["calls"] = attempts
        copy, provider, model, adjusted, script = teach(
            spec, tool, result, prompt, attempts, recovery_dir=recovery_dir,
        )
        info.update(provider=provider, model=model, calls=attempts)
    with step("materials") as info:
        package = study_materials(spec, tool, result, copy, provider, model, adjusted)
        info.update(exercises=len(package.exercises), quiz=len(package.quiz), cards=len(package.flashcards))
    return package, script


def _fallback_distractors(target, existing):
    """Build mathematically distinct wrong options only if sibling variants yielded fewer than 3."""
    options = list(existing)
    if isinstance(target.value, (int, float)):
        base = float(target.value)
        candidates = (
            [base * f for f in (0.5, 1.5, 2.0, 2.5, 0.25, 3.0)]
            if base != 0
            else [1.0, 2.0, -1.0, 0.5]
        )
        for val in candidates:
            text = (f"{val:.9g}" + (f" {target.unit}" if target.unit else "")).strip()
            if text != target.display and text not in options:
                options.append(text)
            if len(options) == 3:
                return options
    for alt in (f"−({target.display})", f"2·({target.display})", f"({target.display}) / 2", f"({target.display}) + 1"):
        if alt != target.display and alt not in options:
            options.append(alt)
        if len(options) == 3:
            return options
    return options


def study_materials(spec, tool, result, copy, provider, model, adjusted):
    exercises = []
    for n in range(1, 6):
        statement, inputs = tool.variant(tool, spec.inputs, n)
        solution = tool.solve(tool, inputs)
        check(solution.answers.keys() == result.answers.keys())
        exercises.append(Practice(statement=statement, given=inputs, solution=solution))
    quiz = []
    for idx, ex in enumerate(exercises):
        targets = ex.solution.final()
        target = targets[idx % len(targets)]
        alternatives = [s.display for other in exercises for s in other.solution.final()
                        if s.id == target.id and s.display != target.display]
        options = list(dict.fromkeys(alternatives))[:3]
        if len(options) < 3:
            options = _fallback_distractors(target, options)
        check(len(options) == 3)
        position = [2, 0, 3, 1, 2][idx]
        options.insert(position, target.display)
        quiz.append(Assessment(prompt=f"{ex.statement} Selecciona la respuesta para «{target.title}».",
                               options=options, difficulty=["básico", "básico", "intermedio", "intermedio", "avanzado"][idx],
                               correct_index=position, quantity=target.id, exercise=idx,
                               explanation=f"{target.explanation} {target.substitution} → {target.display}."))
    variables = {k: item.label + (f" ({item.unit})" if item.unit else "") for k, item in spec.inputs.items()}
    use_hint = provider == "openrouter"
    theory = Theory(overview=copy["concept"] + (" " + copy["hint"] if use_hint else ""), variables=variables, assumptions=spec.assumptions,
                    equations={s.title: s.formula for s in result.steps if not s.id.startswith("op") and s.id != "si"})
    facts = ", ".join(d.label + " " + str(d.value) + (" " + d.unit if d.unit else "")
                      for k,d in spec.inputs.items() if k != "target") or spec.topic
    cards = [Flashcard(question=q, answer=a) for q, a in [
        ("¿Qué idea permite resolver este problema?", tool.principle),
        ("¿Qué datos usamos en este ejemplo?", facts),
        ("¿Qué detalle conviene revisar?", tool.mistake),
        ("¿Qué obtuvimos al resolverlo?", " · ".join(f"{s.title} = {s.display}" for s in result.final())),
        ("¿Cómo se comprobó el cálculo?", ". ".join(result.checks) + ".")]]
    package = StudyPackage(topic=spec.topic or tool.title, audience=LEVELS[spec.level], provider=provider, educator_model=model,
                           normalized_fields=adjusted, solution=result, theory=theory, summary=copy["takeaway"],
                           exercises=exercises, quiz=quiz, flashcards=cards)
    return package
