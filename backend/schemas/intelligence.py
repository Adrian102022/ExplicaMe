from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, FiniteFloat, field_validator, model_validator

QuantityName = Literal["speed", "angle", "height", "gravity", "time", "mass", "acceleration", "current", "resistance",
                       "voltage", "molar_mass", "amount", "radius"]
Unknown = Literal["vx", "vy0", "t_apex", "h_max", "t_flight", "range", "impact_speed", "impact_angle_deg"]
ObjectName = Literal["balón", "pelota", "piedra", "proyectil", "flecha", "bala", "cohete"]


class Extraction(BaseModel):
    """El proveedor ubica citas y clasifica. Los números se leen en Python."""
    model_config = ConfigDict(extra="forbid", strict=True)

    phenomenon: Literal["projectile", "unsupported"]
    tool: Literal["solve_projectile", "none"]
    speed: str | None
    angle: str | None
    height: str | None
    gravity: str | None
    elevated: bool
    custom_gravity: bool
    unknowns: list[Unknown]
    object_name: ObjectName

    @model_validator(mode="after")
    def coherent_selection(self):
        if (self.phenomenon == "projectile") != (self.tool == "solve_projectile"):
            raise ValueError("Herramienta incompatible con el fenómeno.")
        return self


class Given(BaseModel):
    model_config = ConfigDict(extra="forbid")
    value: FiniteFloat
    unit: Literal["m/s", "°", "m", "m/s²"]
    source: Literal["enunciado", "aclaración", "supuesto"]
    evidence: str | None = None


class ProblemSpec(BaseModel):
    model_config = ConfigDict(extra="forbid")
    phenomenon: Literal["projectile"] = "projectile"
    # Project specifications saved before phase 4 only supported this solver.
    tool: Literal["solve_projectile"] = "solve_projectile"
    interpreter: Literal["local", "openrouter"]
    interpreter_model: str | None = None
    speed: Given | None = None
    angle: Given | None = None
    height: Given | None = None
    gravity: Given | None = None
    object_name: ObjectName
    unknowns: list[Unknown]
    assumptions: list[str]


class Clarification(BaseModel):
    field: str = Field(pattern=r"^[a-zA-Z][a-zA-Z0-9_]{0,40}$")
    question: str
    unit: str


class ClarificationReply(BaseModel):
    field: str = Field(pattern=r"^[a-zA-Z][a-zA-Z0-9_]{0,40}$")
    answer: str = Field(min_length=1, max_length=80)

    @field_validator("answer", mode="before")
    @classmethod
    def trim(cls, value):
        return value.strip() if isinstance(value, str) else value
