from datetime import date
from typing import Annotated, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

from app.models.fees import Frequency
from app.schemas.money import Category, Money

YearLabel = Annotated[str, StringConstraints(pattern=r"^\d{4}-\d{2}$")]
ClassName = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=20)]
HeadName = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=50)]
SortOrder = Annotated[int, Field(ge=0, le=10_000)]
DueDay = Annotated[int, Field(ge=1, le=28)]


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Output(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class AcademicYearCreate(Input):
    label: YearLabel
    starts_on: date
    ends_on: date

    @model_validator(mode="after")
    def ends_after_it_starts(self) -> Self:
        if self.ends_on <= self.starts_on:
            raise ValueError("ends_on must be after starts_on")
        return self


class AcademicYearUpdate(Input):
    starts_on: date | None = None
    ends_on: date | None = None
    # A year stops being current when another one is made current.
    is_current: Literal[True] | None = None


class AcademicYearRead(Output):
    id: int
    label: str
    starts_on: date
    ends_on: date
    is_current: bool


class ClassCreate(Input):
    name: ClassName
    sort: SortOrder


class ClassUpdate(Input):
    name: ClassName | None = None
    sort: SortOrder | None = None


class ClassRead(Output):
    id: int
    name: str
    sort: int


class FeeHeadCreate(Input):
    name: HeadName
    frequency: Frequency


class FeeHeadUpdate(Input):
    name: HeadName | None = None
    is_active: bool | None = None


class FeeHeadRead(Output):
    id: int
    name: str
    frequency: Frequency
    is_active: bool


class FeeStructureCreate(Input):
    academic_year_id: int
    class_id: int
    category: Category = "general"
    fee_head_id: int
    amount: Money
    due_day: DueDay


class FeeStructureUpdate(Input):
    amount: Money | None = None
    due_day: DueDay | None = None


class FeeStructureRead(Output):
    id: int
    academic_year_id: int
    class_id: int
    category: str
    fee_head_id: int
    amount: Money
    due_day: int
    version: int
