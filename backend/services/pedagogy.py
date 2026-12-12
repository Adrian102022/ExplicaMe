"""Qualitative lesson writing. The remote provider has no result or key fields."""
import os
import re

from backend.services import openrouter
from backend.services.lesson_validation import Lesson, Narration, Notes
from backend.services.teaching import PedagogicalValidationError, redact
from explicame.script import TEACHING_ANCHORS, teaching_script


def local_lesson(spec, audience):
    overview, vx, flight, distance = {
        "general": (
            "Piensa en la sombra que avanza por el suelo a ritmo constante. Mientras tanto, el objeto sube cada vez "
            "más despacio y luego cae cada vez más rápido. Al juntar el avance y la caída aparece la parábola.",
            "El coseno del ángulo nos dice qué parte de la rapidez inicial lleva el objeto hacia delante. "
            "Esa parte se mantiene durante el vuelo.",
            "Busca cuándo la altura llega al suelo. Elige el tiempo positivo, que corresponde al aterrizaje.",
            "Multiplica lo que avanza por unidad de tiempo por todo el tiempo que pasa en el aire.",
        ),
        "students": (
            "Separa el movimiento en ejes. En el horizontal la velocidad se mantiene. En el vertical la gravedad "
            "hace que la altura dependa del cuadrado del tiempo. Al combinar ambos movimientos obtienes una parábola.",
            "Multiplica la rapidez inicial por el coseno del ángulo. Como la gravedad actúa hacia abajo, "
            "la velocidad horizontal se conserva.",
            "Iguala la altura al nivel del suelo y resuelve la ecuación cuadrática. La raíz positiva da el instante de llegada.",
            "Multiplica la componente horizontal por el tiempo de vuelo completo, incluida la bajada.",
        ),
        "advanced": (
            "Al separar las componentes del movimiento se obtiene una coordenada horizontal lineal en el tiempo "
            "y una vertical cuadrática. Eliminar el tiempo da una parábola cóncava hacia abajo.",
            "Proyecta la velocidad inicial sobre el eje horizontal con el coseno. La ausencia de fuerza horizontal "
            "conserva esta componente.",
            "Resuelve la ecuación cuadrática de la posición vertical al nivel del suelo. La raíz positiva corresponde al impacto.",
            "Evalúa la posición horizontal en el instante de impacto usando la velocidad horizontal constante.",
        ),
    }[audience]
    overview += (" Al salir por encima del suelo, la caída desde la cima dura más que el ascenso."
                 if spec.height.value else " Como la salida y la llegada están al mismo nivel, el ascenso y la caída duran lo mismo."
                 " Al aterrizar recupera la rapidez inicial, pero la componente vertical de la velocidad apunta hacia abajo.")
    return Lesson(
        overview=overview,
        summary="La altura de salida influye en el tiempo en el aire. Ese tiempo determina cuánto avanza el objeto a velocidad horizontal constante.",
        narration=Narration(hook="¿Qué distancia recorrerá antes de tocar el suelo?",
                            split="Descompón la velocidad inicial según los ejes.",
                            apex="Al llegar arriba, el objeto deja de subir."),
        notes=Notes(
            vx=vx,
            vy0="Multiplica la rapidez inicial por el seno del ángulo para obtener la componente vertical inicial.",
            t_apex="En la cima se anula la velocidad vertical. Divide su valor inicial entre la magnitud de la gravedad.",
            h_max="Suma a la altura de salida lo que sube el objeto hasta que se anula su velocidad vertical.",
            t_flight=flight,
            range=distance,
            impact_speed="Calcula la velocidad vertical al aterrizar y combina ambas componentes con el teorema de Pitágoras.",
            impact_angle_deg="Compara la magnitud de la velocidad descendente con la horizontal para hallar el ángulo bajo la horizontal.",
        ),
        practice=["Una tenista golpea una pelota.", "Un balón sale despedido hacia la portería.",
                  "Una fuente lanza un chorro de agua. Sigue una gota.", "Una jugadora lanza una pelota de béisbol.",
                  "En el laboratorio se lanza una esfera de goma."],
        quiz=["¿Cómo cambia la velocidad horizontal si se desprecia el aire?",
              "¿Qué magnitud se anula justo en la cima de la trayectoria?",
              "¿Cómo se comparan los tiempos de bajada y subida si la salida está por encima del suelo y la llegada en el suelo?"],
        cards=["¿Cómo calculas la velocidad horizontal y por qué se mantiene?",
               "¿Cómo obtienes la componente vertical inicial?", "¿Cómo encuentras el tiempo hasta la cima?",
               "¿Cómo identificas el tiempo de vuelo?", "¿Cómo calculas el alcance horizontal?"],
    )


def write_lesson(spec, audience, solution, problem="", *, normalized_fields=None, attempts=None,
                 recovery_dir=None, recover_from=None):
    local = local_lesson(spec, audience)
    mode = os.getenv("EXPLICAME_EDUCATOR", "local").strip().lower()
    if mode == "openrouter" or recover_from is not None:
        try:
            context = {"problem": problem, "topic": "Tiro parabólico", "level": audience,
                       "assumptions": spec.assumptions,
                       "verified_results": {key: solution["results"][key] for key in spec.unknowns}}
            verification = {"tool": "solve_projectile", "solution": solution}

            def validate(copy, adjusted):
                if set(re.findall(r"\w+", copy["hook"].lower())).intersection(TEACHING_ANCHORS):
                    raise PedagogicalValidationError(
                        stage="editorial", field="hook", rule="scene_anchor_conflict",
                        reason="El gancho altera las señales de escena.",
                    )
                narration = Narration(hook=copy["hook"], split=local.narration.split, apex=local.narration.apex)
                script = teaching_script(solution, audience, narration)
                lesson = local.model_copy(update={"overview": copy["concept"] + " " + copy["hint"],
                                                  "summary": copy["takeaway"], "narration": narration})
                return lesson, adjusted, script

            (lesson, changes, script), model = redact(
                context, "projectile_teaching_lesson", validate,
                attempts if attempts is not None else [],
                verification=verification, recovery_dir=recovery_dir, recover_from=recover_from,
            )
            if normalized_fields is not None:
                normalized_fields.extend(changes)
            return lesson, "openrouter", model, script
        except (openrouter.InterpretationError, ValueError):
            if os.getenv("EXPLICAME_STRICT_REMOTE") == "1":
                raise openrouter.InterpretationError("El redactor remoto no entregó contenido válido para este problema.") from None
    return local, "local" if mode == "local" else "local_fallback", None, teaching_script(solution, audience)
