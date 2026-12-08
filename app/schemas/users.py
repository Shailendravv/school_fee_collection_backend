from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from app.models.user import Role
from app.schemas.auth import UserRead

# Deliberately loose: sample data uses reserved domains that strict validators reject.
Email = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True,
        to_lower=True,
        max_length=254,
        pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$",
    ),
]
FullName = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
StaffRole = Literal[Role.CASHIER, Role.ACCOUNTANT, Role.ADMIN]


class UserCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    full_name: FullName
    email: Email
    role: StaffRole


class UserUpdate(BaseModel):
    """Only the fields sent are changed."""

    model_config = ConfigDict(extra="forbid")

    full_name: FullName | None = None
    email: Email | None = None
    role: StaffRole | None = None
    is_active: bool | None = None
    reset_password: bool = False


class StaffRead(UserRead):
    is_active: bool


class StaffWithPassword(BaseModel):
    user: StaffRead
    temporary_password: str | None = Field(
        default=None, description="Shown once; hand it to the staff member."
    )


class PasswordChange(BaseModel):
    current_password: str = Field(min_length=1, max_length=128)
    new_password: str = Field(min_length=1, max_length=128)
