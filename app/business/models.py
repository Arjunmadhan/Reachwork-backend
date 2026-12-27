from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, EmailStr, Field, HttpUrl, StringConstraints, field_validator

Short = Annotated[str, StringConstraints(strip_whitespace=True, max_length=250)]
Required = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=250)]
Notes = Annotated[str, StringConstraints(strip_whitespace=True, max_length=3000)]


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid")
    version: int = Field(ge=0)


class BusinessInput(Input):
    name: Required
    industry: Required
    offer: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=3000)]
    region: Required
    service_areas: Short = ""
    website: HttpUrl | None = None
    contact_email: EmailStr | None = None
    phone: Short = ""
    pricing_notes: Notes = ""
    capacity_notes: Notes = ""
    instructions: Notes = ""

    @field_validator("website", "contact_email", mode="before")
    @classmethod
    def blank_optional(cls, value):
        return None if value == "" else value


class RequirementInput(Input):
    name: Required
    goal: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=3000)]
    audience: Required
    location: Short = ""
    minimum_value: float | None = Field(default=None, ge=0, le=1_000_000_000, allow_inf_nan=False)
    currency: Literal["INR", "USD", "EUR", "GBP", "AED", "SGD"] = "INR"
    exclusions: Notes = ""
    source: Literal["AI decides", "Web research", "Local listings", "Existing contacts"] = "AI decides"
    channel: Literal["AI recommends", "Email", "WhatsApp", "SMS", "Telegram", "Call"] = "AI recommends"
    approval: Literal["Review before sending", "Draft only", "Auto-run within saved limits"] = "Review before sending"
    send_limit: int = Field(default=25, ge=1, le=10000)
    instructions: Notes = ""
    status: Literal["Draft", "Active", "Archived"] = "Draft"
