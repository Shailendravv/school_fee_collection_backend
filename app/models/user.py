from datetime import datetime
from enum import StrEnum

from sqlalchemy import BigInteger, String, Text, UniqueConstraint, false, func, true
from sqlalchemy.dialects.postgresql import CITEXT, ENUM, TIMESTAMP
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base


class Role(StrEnum):
    CASHIER = "cashier"
    ACCOUNTANT = "accountant"
    ADMIN = "admin"
    PARENT = "parent"


STAFF_ROLES = (Role.CASHIER, Role.ACCOUNTANT, Role.ADMIN)


class User(Base):
    __tablename__ = "users"
    __table_args__ = (
        UniqueConstraint("email", name="users_email_key"),
        UniqueConstraint("phone", name="users_phone_key"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    email: Mapped[str | None] = mapped_column(CITEXT)
    phone: Mapped[str | None] = mapped_column(String(15))
    full_name: Mapped[str] = mapped_column(Text)
    password_hash: Mapped[str | None] = mapped_column(Text)
    role: Mapped[Role] = mapped_column(
        ENUM(
            Role,
            name="user_role",
            create_type=False,
            values_callable=lambda roles: [role.value for role in roles],
        )
    )
    is_active: Mapped[bool] = mapped_column(server_default=true(), default=True)
    created_at: Mapped[datetime] = mapped_column(
        TIMESTAMP(timezone=True), server_default=func.now()
    )
    must_change_password: Mapped[bool] = mapped_column(server_default=false(), default=False)
