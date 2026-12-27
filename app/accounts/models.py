from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, EmailStr, Field, StringConstraints

Permission = Literal[
    "discover_leads", "manage_contacts", "draft_outreach", "view_inbox",
    "approve_outreach", "approve_meetings", "manage_agents", "view_tools",
    "manage_knowledge", "view_pipeline", "view_campaigns", "view_reports",
    "view_requirements", "manage_requirements",
]
PERMISSIONS = list(Permission.__args__)

MemberRole = Literal["Manager", "Staff"]
Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]
Password = Annotated[str, Field(min_length=8, max_length=128)]


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Credentials(Input):
    email: EmailStr
    password: Password


class Signup(Credentials):
    name: Name
    business: Name


class Access(Input):
    role: MemberRole
    permissions: list[Permission] = Field(max_length=len(PERMISSIONS))


class NewMember(Credentials, Access):
    name: Name


class PasswordReset(Input):
    password: Password
