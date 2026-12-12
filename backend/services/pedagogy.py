"""Qualitative lesson writing. The remote provider has no result or key fields."""
import json
import os
import re

from pydantic import BaseModel, ConfigDict, Field, model_validator

from backend.services import openrouter


class Notes(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    vx: str
    vy0: str
    t_apex: str
    h_max: str
    t_flight: str
    range: str
    impact_speed: str
    impact_angle_deg: str


class Lesson(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    overview: str
    notes: Notes
    practice: list[str] = Field(min_length=5, max_length=5)
    quiz: list[str] = Field(min_length=3, max_length=3)
    cards: list[str] = Field(min_length=5, max_length=5)

    @model_validator(mode="after")
    def qualitative_only(self):
        # Only Spanish prose. Reject digits, units, equations, values written as words and markup.
        for text in [self.overview, *self.notes.model_dump().values(), *self.practice, *self.quiz, *self.cards]:
            if not re.fullmatch(r"[ A-Za-záéíóúüñÁÉÍÓÚÜÑ¿?,.¡!]{12,650}", text) or re.search(
                r"\b(?:cero|uno|dos|tres|cuatro|cinco|seis|siete|ocho|nueve|diez|once|doce|trece|catorce|"
                r"quince|dieci\w+|veint\w+|treinta|cuarenta|cincuenta|sesenta|setenta|ochenta|noventa|"
                r"cien|ciento|quinient[oa]s|\w+cient[oa]s|mil|miles|mill[oó]n\w*|"
                r"mitad|doble|triple|metros?|segundos?|grados?|radianes?|por ciento)\b", text, re.I
            ):
                raise ValueError("El material debe ser cualitativo.")
        for group in [self.quiz, self.cards, self.practice]:
            if len(set(group)) != len(group):
                raise ValueError("Contenido repetido.")
        if any(not q.startswith("¿") or not q.endswith("?") for q in self.quiz + self.cards):
            raise ValueError("Pregunta incompleta.")
        # The order matters: options and answers come from known concepts, not model output.
        topics = [
            (r"horizontal", r"velocidad|componente"),
            (r"cima|punto más alto|altura máxima|vértice", r"anula|desaparece"),
            (r"subida|ascenso|subir", r"bajada|descenso|caída|bajar", r"altura|encima|elevad|más alto"),
            (r"horizontal",), (r"vertical",),
            (r"cima|punto más alto|altura máxima|vértice|ascenso",),
            (r"vuelo|aterrizaje|llegar al suelo",), (r"alcance|distancia horizontal",),
        ]
        for question, terms in zip(self.quiz + self.cards, topics, strict=True):
            if not all(re.search(term, question, re.I) for term in terms):
                raise ValueError("Pregunta incompatible con la clave.")
        if re.search(r"\bno\b", self.quiz[1], re.I):
            raise ValueError("La pregunta invierte el sentido de la respuesta.")
        return self


INSTRUCTIONS = """Redacta material de tiro parabólico ideal en español según el público.
Solo prosa cualitativa, sin cifras, cantidades en palabras, unidades, fórmulas o símbolos.
Usa letras, espacios, puntos, comas y signos de interrogación. Cada campo debe tener al menos doce caracteres.
overview explica por qué la trayectoria es una parábola y cómo influye la altura inicial.
notes explica cómo obtener cada magnitud en una frase. Usa lenguaje válido tanto para el original como
para ejercicios con otros ángulos y velocidades. Para el vuelo usa la raíz positiva.
practice contiene cinco situaciones distintas de lanzamiento, una oración cada una, sin fijar altura,
ángulo ni rapidez. Python añadirá los datos y las incógnitas.
quiz contiene tres preguntas, en este orden y con estos significados exactos, sin responderlas:
cómo cambia la velocidad horizontal sin aire, qué magnitud se anula en la cima,
cómo se comparan la bajada y la subida si se lanza desde una altura sobre el suelo y aterriza en el suelo.
cards contiene cinco preguntas de repaso que se contestan con las notas de vx, vy0, t_apex, t_flight y range
respectivamente. Menciona en orden horizontal, vertical, cima, vuelo y alcance.
Cada pregunta empieza por ¿ y termina en ?. No incluyas claves de respuesta."""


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
                 if spec.height.value else " Como la salida y la llegada están al mismo nivel, el ascenso y la caída duran lo mismo.")
    return Lesson(
        overview=overview,
        notes=Notes(
            vx=vx,
            vy0="Usa el seno del ángulo para obtener la parte de la velocidad inicial que apunta hacia arriba.",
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


def write_lesson(spec, audience):
    mode = os.getenv("EXPLICAME_EDUCATOR", "local").strip().lower()
    if mode == "local":
        return local_lesson(spec, audience), "local"
    if mode == "openrouter":
        try:
            context = json.dumps({"audience": audience, "elevated": spec.height.value > 0,
                                  "unknowns": spec.unknowns, "object": spec.object_name}, ensure_ascii=False)
            lesson = openrouter.request_structured(context, *openrouter.credentials(mode),
                                                   instructions=INSTRUCTIONS, schema=Lesson,
                                                   name="projectile_lesson", tokens=2200)
            return lesson, "openrouter"
        except openrouter.InterpretationError:
            pass
    # A provider outage must not block the verified local lesson or the video.
    return local_lesson(spec, audience), "local_fallback"
