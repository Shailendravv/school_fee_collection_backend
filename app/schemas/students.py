import re
from typing import Annotated, Literal

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, StringConstraints

from app.schemas.money import Category

AdmissionNo = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=30)]
PersonName = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
Section = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=5)]
StudentStatus = Literal["active", "inactive"]


def normalise_phone(value: str) -> str:
    """Store one spelling, so a search by phone finds it: +91 and ten digits for India."""
    compact = re.sub(r"[\s\-()]", "", value)
    indian = re.fullmatch(r"(?:\+91|91|0)?(\d{10})", compact)
    if indian:
        return f"+91{indian[1]}"
    if re.fullmatch(r"\+\d{8,14}", compact):
        return compact
    raise ValueError("Enter a valid phone number")


def mask_phone(value: str | None) -> str | None:
    if not value:
        return None
    local = value.removeprefix("+91")
    return f"{local[:2]}{'x' * max(len(local) - 4, 0)}{local[-2:]}"


Phone = Annotated[str, Field(max_length=20), AfterValidator(normalise_phone)]


class StudentCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    admission_no: AdmissionNo
    name: PersonName
    class_id: int
    section: Section | None = None
    parent_name: PersonName | None = None
    parent_phone: Phone | None = None
    category: Category = "general"


class StudentUpdate(BaseModel):
    """Only the fields sent are changed; sending null clears an optional one."""

    model_config = ConfigDict(extra="forbid")

    name: PersonName | None = None
    class_id: int | None = None
    section: Section | None = None
    parent_name: PersonName | None = None
    parent_phone: Phone | None = None
    category: Category | None = None
    status: StudentStatus | None = None


class StudentListItem(BaseModel):
    id: int
    admission_no: str
    name: str
    class_name: str = Field(serialization_alias="class")
    section: str | None
    category: str
    status: str
    parent_phone_masked: str | None


class StudentRead(BaseModel):
    id: int
    admission_no: str
    name: str
    class_id: int
    class_name: str = Field(serialization_alias="class")
    section: str | None
    parent_name: str | None
    parent_phone: str | None
    category: str
    status: str
