from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StringConstraints


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


Short = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=250)]
Notes = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=3000)]
OptionalNotes = Annotated[str, StringConstraints(strip_whitespace=True, max_length=3000)]


class Draft(StrictModel):
    name: Short
    goal: Notes
    audience: Short
    location: Annotated[str, StringConstraints(strip_whitespace=True, max_length=250)]
    source: Literal["AI decides", "Web research", "Local listings", "Existing contacts"]
    minimum_value: float | None = Field(ge=0, le=1_000_000_000, allow_inf_nan=False)
    currency: Literal["INR", "USD", "EUR", "GBP", "AED", "SGD"]
    exclusions: OptionalNotes
    instructions: OptionalNotes


class Opportunity(StrictModel):
    service: Short
    reason: Notes
    evidence_to_check: Notes


class Research(StrictModel):
    source: Literal["Web research", "Local listings", "Existing contacts"]
    why: Notes
    query: Short


class Plan(StrictModel):
    reply: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=5000)]
    draft: Draft | None
    opportunities: list[Opportunity] = Field(max_length=6)
    research: list[Research] = Field(max_length=3)
    questions: list[Short] = Field(max_length=5)


class CreateChat(StrictModel):
    requirement_id: UUID | None = None


class MessageInput(StrictModel):
    version: int = Field(ge=1)
    message: Notes


class ApplyPlan(StrictModel):
    version: int = Field(ge=1)
    mode: Literal["new", "update"] = "new"
    requirement_version: int | None = Field(default=None, ge=1)
