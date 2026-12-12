"""Validate the complete provider draft before normalizing any of its prose."""
import re

from pydantic import BaseModel, ConfigDict, Field, model_validator

from explicame.script import TEACHING_ANCHORS, count_words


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


class NarrationDraft(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    hook: str
    split: str
    apex: str


class Narration(NarrationDraft):
    @model_validator(mode="after")
    def scene_cues(self):
        if not (re.fullmatch(r"¿[\w ,]+\?", self.hook)
                and re.fullmatch(r"Descompón [\w ,]+\.", self.split, re.I)
                and re.fullmatch(r"[\w ,]+\.", self.apex)):
            raise ValueError("Formato de locución incompatible.")
        for name, line in self.model_dump().items():
            if not valid_cues(name, line):
                raise ValueError("La locución altera las señales de escena.")
        return self


def valid_cues(name, text):
    cues = [word for word in re.findall(r"\w+", text.lower()) if word in TEACHING_ANCHORS]
    return 6 <= count_words(text) <= 10 and cues == {"hook": [], "split": ["descompón"], "apex": ["arriba"]}[name]


class LessonDraft(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    overview: str
    summary: str
    narration: NarrationDraft
    notes: Notes
    practice: list[str] = Field(min_length=5, max_length=5)
    quiz: list[str] = Field(min_length=3, max_length=3)
    cards: list[str] = Field(min_length=5, max_length=5)

    @model_validator(mode="after")
    def qualitative_only(self):
        # Check even the sentences we may later remove. A factor in the symbolic
        # height formula is accepted only here and replaced by a Python-owned note.
        notes = self.notes.model_dump()
        notes["h_max"] = re.sub(r"\bdoble\s+(?=(?:de la )?(?:aceleración|gravedad)\b)", "",
                                notes["h_max"], flags=re.I)
        for text in [self.overview, self.summary, *self.narration.model_dump().values(),
                     *notes.values(), *self.practice, *self.quiz, *self.cards]:
            if not re.fullmatch(r"[ \t\r\nA-Za-záéíóúüñÁÉÍÓÚÜÑ¿?,.¡!]{12,650}", text) or re.search(
                r"\b(?:cero|uno|dos|tres|cuatro|cinco|seis|siete|ocho|nueve|diez|once|doce|trece|catorce|"
                r"quince|dieci\w+|veint\w+|treinta|cuarenta|cincuenta|sesenta|setenta|ochenta|noventa|"
                r"cien|ciento|quinient[oa]s|\w+cient[oa]s|mil|miles|mill[oó]n\w*|"
                r"mitad|doble|triple|cuádruple|kilómetros?|centímetros?|metros?|segundos?|grados?|radianes?|por ciento|"
                r"m|s|km|cm|ms|kg|nan|infinito)\b", text, re.I
            ):
                raise ValueError("El material debe ser cualitativo.")
        return self


QUIZ_TOPICS = (
    (r"horizontal", r"velocidad|componente"),
    (r"cima|punto más alto|altura máxima|vértice", r"anula|desaparece"),
    (r"subida|ascenso|subir", r"bajada|descenso|caída|bajar", r"altura|encima|elevad|más alto"),
)
CARD_TOPICS = {
    "vx": (r"\bhorizontal\b", r"velocidad|componente"),
    "vy0": (r"\bvertical\b", r"inicial|salida|lanzamiento"),
    "t_apex": (r"cima|punto más alto|altura máxima|vértice|ascenso", r"tiempo|cuánto tarda|instante"),
    "t_flight": (r"vuelo|aterrizaje|llegar al suelo", r"tiempo|cuánto|duración"),
    "range": (r"alcance|distancia horizontal",),
}


def matches(text, terms):
    return all(re.search(term, text, re.I) for term in terms)


class Lesson(LessonDraft):
    """Only this stricter type may reach the package and the voice engine."""
    narration: Narration

    @model_validator(mode="after")
    def aligned(self):
        if re.search(r"\bdoble\b", self.notes.h_max, re.I):
            raise ValueError("La explicación de altura debe ser cualitativa.")
        for group in [self.quiz, self.cards, self.practice]:
            if len({s.casefold().strip(" ¿?.!") for s in group}) != len(group):
                raise ValueError("Contenido repetido.")
        # The order matters: options and answers come from known concepts, not model output.
        for group in ("quiz", "cards"):
            if not all(aligned_question(group, idx, q) for idx, q in enumerate(getattr(self, group))):
                raise ValueError("Pregunta incompatible con la clave.")
        return self


# These notes also explain the variants. They must describe the method, not
# a coincidence particular to one launch or a reference to the preceding step.
NOTE_TOPICS = {
    "vx": (r"horizontal", r"\bcoseno\b", r"inicial"),
    "vy0": (r"vertical|hacia arriba", r"\bseno\b", r"(?:velocidad|rapidez) inicial"),
    "t_apex": (r"vertical|hacia arriba", r"gravedad|aceleración", r"divid|entre"),
    "h_max": (r"altura (?:inicial|de (?:salida|lanzamiento))", r"suma|añade"),
    "t_flight": (r"suelo|aterrizaje|altura", r"positiv"),
    "range": (r"horizontal|avanza", r"tiempo|vuelo"),
    "impact_speed": (r"componentes|pitágoras|energía",),
    "impact_angle_deg": (r"horizontal", r"vertical|descendente"),
}


def question_text(text):
    return "¿" + text.strip(" ¿?.") + "?"


def aligned_question(group, index, question):
    terms = QUIZ_TOPICS if group == "quiz" else tuple(CARD_TOPICS.values())
    if not matches(question, terms[index]) or not re.fullmatch(r"¿[^¿?]+\?", question):
        return False
    if group == "cards" or index == 1:
        return not re.search(r"\bno\b", question, re.I)
    if index == 0:
        return not re.search(r"\bcon (?:aire|resistencia|rozamiento)", question, re.I)
    return not re.search(r"misma altura|mismo nivel|desde el suelo", question, re.I)


def voice_line(name, text, reference):
    # Never cut a sentence at a word limit. Preserve its meaning or use a
    # complete scene-specific line with the expected timing cue.
    line = re.split(r"(?<=[.?!])\s+", text, maxsplit=1)[0]
    line = question_text(line) if name == "hook" else line.rstrip(".") + "."
    topics = {
        "hook": (r"dónde|distancia|lejos",),
        "split": (r"^descompón ", r"velocidad|rapidez"),
        "apex": (r"arriba", r"deja de subir|termina (?:el|su) ascenso|se detiene el ascenso"),
    }
    candidate = reference.model_dump()
    candidate[name] = line
    if matches(line, topics[name]) and not re.search(r"\bno\b", line, re.I):
        try:
            Narration.model_validate(candidate)
            return line
        except ValueError:
            pass
    return getattr(reference, name)


def normalize_lesson(draft: LessonDraft, reference: Lesson, *, elevated: bool) -> tuple[Lesson, list[str]]:
    """Repair only individual fields of a structurally valid, non-numerical draft."""
    changes = []
    retained = False

    def record(path, original, corrected):
        nonlocal retained
        if original != corrected:
            changes.append(path)
        else:
            retained = True
        return corrected

    def clean(text):
        return " ".join(text.split())

    overview = clean(draft.overview)
    summary = clean(draft.summary)
    # Speed can be equal at equal heights. The velocity vector changes direction.
    unsafe = (r"\bvelocidad\b.{0,35}(?:igual|misma|idéntica)|(?:igual|misma|idéntica).{0,35}\bvelocidad\b|"
              r"(?:velocidad|rapidez) (?:total )?se anula|gravedad (?:se anula|desaparece)")
    if elevated:
        unsafe += r"|mismo nivel|misma altura|duran lo mismo|simétric|sale del suelo"
    if not matches(overview, (r"parábol|parabólic", r"altura|nivel|suelo")) or re.search(unsafe, overview, re.I):
        overview = reference.overview
    if not matches(summary, (r"tiempo|vuelo", r"distancia|alcance|avanza")) or re.search(unsafe, summary, re.I):
        summary = reference.summary

    notes = {}
    for key, text in draft.notes.model_dump().items():
        line = clean(text)
        if not matches(line, NOTE_TOPICS[key]) or re.search(unsafe + r"|\bdoble\b", line, re.I):
            line = getattr(reference.notes, key)
        notes[key] = record(f"notes.{key}", text, line)

    narration = {
        key: record(f"narration.{key}", text, voice_line(key, clean(text), reference.narration))
        for key, text in draft.narration.model_dump().items()
    }

    def questions(group):
        result = []
        for idx, text in enumerate(getattr(draft, group)):
            question = question_text(clean(text))
            if not aligned_question(group, idx, question):
                question = getattr(reference, group)[idx]
            result.append(record(f"{group}.{idx}", text, question))
        return result

    practice = []
    conflict = r"altura|mesa|torre|terraplén|azotea|acantilado|balcón"
    if elevated:
        conflict += r"|nivel|piso|suelo|regresa|vuelve"
    for idx, text in enumerate(draft.practice):
        # The exercise builder supplies the launch height and landing plane.
        line = clean(text)
        if re.search(fr"\b({conflict})\b", line, re.I):
            line = reference.practice[idx]
        practice.append(record(f"practice.{idx}", text, line))

    lesson = Lesson(overview=record("overview", draft.overview, overview),
                    summary=record("summary", draft.summary, summary),
                    narration=Narration(**narration), notes=Notes(**notes),
                    cards=questions("cards"), quiz=questions("quiz"), practice=practice)
    if not retained and lesson == reference:
        raise ValueError("El borrador no conserva contenido del proveedor.")
    return lesson, sorted(changes)
