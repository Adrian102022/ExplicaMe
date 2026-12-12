"""Shared contracts for planned calculations. Version one remains projectile-only."""
from dataclasses import dataclass
from typing import Callable, Literal
from pydantic import Field, FiniteFloat, model_validator

from backend.schemas.education import Material, Flashcard, Theory
from backend.services.openrouter import InterpretationError


class Datum(Material):
    label: str
    value: str | FiniteFloat
    unit: str = ""
    source: Literal["enunciado", "aclaración", "supuesto", "ejercicio"] = "enunciado"
    evidence: str | None = None


class Plan(Material):
    version: Literal[2] = 2
    subject: Literal["physics", "math", "chemistry", "academic"]
    tool: str
    topic: str
    level: str
    interpreter: Literal["local", "openrouter"]
    interpreter_model: str | None = None
    inputs: dict[str, Datum]
    unknowns: list[str]
    assumptions: list[str]
    method: str | None = None
    discipline: str | None = None
    strategy: dict | None = None
    missing: list[dict] = Field(default_factory=list)


class Step(Material):
    id: str
    title: str
    formula: str
    substitution: str
    explanation: str
    value: FiniteFloat | str
    unit: str = ""
    display: str


class Solution(Material):
    steps: list[Step] = Field(min_length=1)
    answers: dict[str, FiniteFloat | str] = Field(min_length=1)
    checks: list[str] = Field(min_length=1)
    exact: bool

    @model_validator(mode="after")
    def aligned(self):
        values = {s.id: s.value for s in self.steps}
        if len(values) != len(self.steps) or not self.answers.items() <= values.items():
            raise ValueError("La respuesta no coincide con los pasos.")
        for s in self.steps:
            if s.display != display(s.value, s.unit):
                raise ValueError("Valor mostrado inconsistente.")
        return self

    def final(self):
        return [s for s in self.steps if s.id in self.answers]


def display(value, unit=""):
    text = value if isinstance(value, str) else f"{value:.9g}"
    return (text + (" " + unit if unit else "")).strip()


def step(key, title, formula, substitution, note, value, unit=""):
    return Step(id=key, title=title, formula=formula, substitution=substitution,
                explanation=note, value=value, unit=unit, display=display(value, unit))


def check(condition):
    if not condition:
        raise InterpretationError("La comprobación independiente falló. Revisa los datos y las unidades.")


class Practice(Material):
    statement: str
    given: dict[str, Datum]
    solution: Solution


class Assessment(Material):
    prompt: str
    options: list[str] = Field(min_length=4, max_length=4)
    difficulty: Literal["básico", "intermedio", "avanzado"]
    correct_index: int = Field(ge=0, le=3)
    explanation: str
    exercise: int = Field(ge=0, lt=5)
    quantity: str


class StudyPackage(Material):
    version: Literal[2] = 2
    topic: str
    audience: str
    provider: Literal["local", "openrouter", "local_fallback"]
    educator_model: str | None = None
    normalized_fields: list[str] = Field(default_factory=list)
    solution: Solution
    theory: Theory
    summary: str
    exercises: list[Practice] = Field(min_length=5, max_length=5)
    flashcards: list[Flashcard] = Field(min_length=5, max_length=5)
    quiz: list[Assessment] = Field(min_length=5, max_length=5)

    @model_validator(mode="after")
    def keys(self):
        if len({ex.statement for ex in self.exercises}) != 5:
            raise ValueError("Ejercicios duplicados.")
        for q in self.quiz:
            correct = {s.id: s.display for s in self.exercises[q.exercise].solution.final()}
            if len(set(q.options)) != 4 or q.options[q.correct_index] != correct.get(q.quantity):
                raise ValueError("Clave de evaluación inválida.")
        return self


@dataclass(frozen=True)
class Tool:
    key: str
    subject: str
    title: str
    example: str
    pattern: str
    targets: tuple[str, ...]
    hook: str
    principle: str
    mistake: str
    read: Callable
    solve: Callable
    variant: Callable
    required: tuple[str, ...] = ()
    assumptions: tuple[str, ...] = ()
