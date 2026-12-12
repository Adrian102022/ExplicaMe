from enum import StrEnum

from pydantic import BaseModel, Field, field_validator

from backend.schemas.education import EducationalPackage
from backend.academy.contracts import StudyPackage
from backend.academy.concepts import ConceptPackage
from backend.schemas.intelligence import Clarification


class Action(StrEnum):
    PREPARE = "prepare"
    VOICE = "voice"
    RENDER = "render"


class Settings(BaseModel):
    auto_produce: bool = False
    subject: str = Field(default="auto", pattern=r"^(auto|physics|math|chemistry)$")
    level: str = Field(default="auto", pattern=r"^(auto|primary|secondary|high|university)$")
    audience: str = Field(default="students", pattern=r"^(students|general|advanced)$")
    format: str = Field(default="vertical", pattern=r"^(vertical|landscape)$")
    style: str = Field(default="visual", pattern=r"^(visual|steps|conceptual)$")


class ProjectInput(Settings):
    prompt: str = Field(max_length=4000)

    @field_validator("prompt", mode="before")
    @classmethod
    def trim_prompt(cls, value):
        if isinstance(value, str):
            return value.strip()
        return value


class GenerateRequest(BaseModel):
    action: Action = Action.PREPARE


class ProjectStatus(BaseModel):
    id: str
    status: str
    phase: str
    stage: int
    error: str | None
    video_seconds: float | None
    video_url: str | None
    download_url: str | None
    video_formats: dict[str, str] = Field(default_factory=dict)
    narration_url: str | None
    timeline: dict = {}
    clarification: Clarification | None = None


class ProjectSummary(ProjectStatus):
    has_package: bool
    title: str
    topic: str
    created_at: str
    settings: Settings


class Project(ProjectSummary):
    prompt: str
    attachments: list[dict]
    explanation: dict | None
    educational_package: EducationalPackage | StudyPackage | ConceptPackage | None
