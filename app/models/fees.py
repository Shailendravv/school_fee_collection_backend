from datetime import date
from decimal import Decimal
from enum import StrEnum

from sqlalchemy import (
    Date,
    ForeignKey,
    Numeric,
    SmallInteger,
    String,
    UniqueConstraint,
    false,
    text,
    true,
)
from sqlalchemy.dialects.postgresql import ENUM
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base


class Frequency(StrEnum):
    MONTHLY = "monthly"
    QUARTERLY = "quarterly"
    TERM = "term"
    ANNUAL = "annual"
    ONE_TIME = "one_time"


class AcademicYear(Base):
    __tablename__ = "academic_years"
    __table_args__ = (UniqueConstraint("label", name="academic_years_label_key"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    label: Mapped[str] = mapped_column(String(9))
    starts_on: Mapped[date] = mapped_column(Date)
    ends_on: Mapped[date] = mapped_column(Date)
    is_current: Mapped[bool] = mapped_column(server_default=false(), default=False)


class SchoolClass(Base):
    __tablename__ = "classes"
    __table_args__ = (UniqueConstraint("name", name="classes_name_key"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(20))
    sort: Mapped[int] = mapped_column(SmallInteger)


class FeeHead(Base):
    __tablename__ = "fee_heads"
    __table_args__ = (UniqueConstraint("name", name="fee_heads_name_key"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(50))
    frequency: Mapped[Frequency] = mapped_column(
        ENUM(
            Frequency,
            name="fee_frequency",
            create_type=False,
            values_callable=lambda items: [item.value for item in items],
        )
    )
    is_active: Mapped[bool] = mapped_column(server_default=true(), default=True)


FEE_STRUCTURE_UNIQUE = "fee_structures_academic_year_id_class_id_category_fee_head__key"


class FeeStructure(Base):
    """The amount charged each time the fee head falls due."""

    __tablename__ = "fee_structures"
    __table_args__ = (
        UniqueConstraint(
            "academic_year_id",
            "class_id",
            "category",
            "fee_head_id",
            "version",
            name=FEE_STRUCTURE_UNIQUE,
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    academic_year_id: Mapped[int] = mapped_column(
        ForeignKey("academic_years.id", name="fee_structures_academic_year_id_fkey")
    )
    class_id: Mapped[int] = mapped_column(
        ForeignKey("classes.id", name="fee_structures_class_id_fkey")
    )
    category: Mapped[str] = mapped_column(
        String(30), server_default=text("'general'"), default="general"
    )
    fee_head_id: Mapped[int] = mapped_column(
        ForeignKey("fee_heads.id", name="fee_structures_fee_head_id_fkey")
    )
    amount: Mapped[Decimal] = mapped_column(Numeric(12, 2))
    due_day: Mapped[int] = mapped_column(SmallInteger)
    version: Mapped[int] = mapped_column(SmallInteger, server_default=text("1"), default=1)
