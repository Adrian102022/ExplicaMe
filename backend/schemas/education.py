"""Versioned study materials. Answer keys always point to a calculated step."""
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, FiniteFloat, model_validator

from backend.schemas.intelligence import Unknown
from explicame.verification import UNITS


class Material(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


def display(value, unit):
    text = f"{value:.2f}" if round(value, 2) or not value else f"{value:.4g}"
    return text + ("" if unit == "°" else " ") + unit


class Step(Material):
    id: Unknown
    title: str
    formula: str
    substitution: str
    value: FiniteFloat
    unit: str
    explanation: str
    display: str

    @model_validator(mode="after")
    def compatible(self):
        if self.unit != UNITS[self.id] or self.display != display(self.value, self.unit):
            raise ValueError("Valor mostrado o unidad incompatible.")
        return self


class WorkedSolution(Material):
    steps: list[Step]
    answers: dict[Unknown, FiniteFloat]

    @model_validator(mode="after")
    def consistent(self):
        values = {step.id: step.value for step in self.steps}
        if values.keys() != UNITS.keys() or len(values) != len(self.steps):
            raise ValueError("Faltan pasos o hay pasos duplicados.")
        if not self.answers or not self.answers.items() <= values.items():
            raise ValueError("La respuesta no coincide con los pasos.")
        return self


class Theory(Material):
    overview: str
    equations: dict[str, str]
    variables: dict[str, str]
    assumptions: list[str]


class Inputs(Material):
    speed: FiniteFloat = Field(gt=0, le=1000)
    angle: FiniteFloat = Field(gt=0, lt=90)
    height: FiniteFloat = Field(ge=0, le=10000)
    gravity: FiniteFloat = Field(gt=0, lt=100)


class Exercise(Material):
    statement: str
    given: Inputs
    unknowns: list[Unknown]
    solution: WorkedSolution

    @model_validator(mode="after")
    def complete(self):
        if self.unknowns != list(self.solution.answers):
            raise ValueError("Las incógnitas y la clave no coinciden.")
        return self


class Question(Material):
    prompt: str
    difficulty: Literal["básico", "intermedio", "avanzado"]
    options: list[str] = Field(min_length=4, max_length=4)
    correct_index: int = Field(ge=0, lt=4)
    explanation: str
    quantity: Unknown | None = None

    @model_validator(mode="after")
    def unique(self):
        if len(set(self.options)) != len(self.options):
            raise ValueError("Opciones repetidas.")
        return self


class Flashcard(Material):
    question: str
    answer: str


class EducationalPackage(Material):
    version: Literal[1] = 1
    audience: Literal["students", "general", "advanced"]
    provider: Literal["local", "local_fallback", "openrouter"]
    educator_model: str | None = None
    normalized_fields: list[str] = Field(default_factory=list)
    summary: str | None = None
    solution: WorkedSolution
    theory: Theory
    input_units: dict[str, str]
    exercises: list[Exercise] = Field(min_length=5, max_length=5)
    quiz: list[Question] = Field(min_length=5, max_length=5)
    flashcards: list[Flashcard] = Field(min_length=5, max_length=5)

    @model_validator(mode="after")
    def check_keys(self):
        if self.input_units != {"speed": "m/s", "angle": "°", "height": "m", "gravity": "m/s²"}:
            raise ValueError("Unidades de entrada incorrectas.")
        formatted = {step.id: step.display for step in self.solution.steps}
        for question in self.quiz:
            if question.quantity and question.options[question.correct_index] != formatted[question.quantity]:
                raise ValueError("La clave del cuestionario no coincide con el cálculo.")
        return self
