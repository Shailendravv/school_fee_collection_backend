from datetime import datetime

from sqlalchemy import BigInteger, ForeignKey, String, Text, UniqueConstraint, func, text
from sqlalchemy.dialects.postgresql import TIMESTAMP
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base


class Student(Base):
    """Deactivated, never deleted: invoices and receipts refer to the row."""

    __tablename__ = "students"
    __table_args__ = (UniqueConstraint("admission_no", name="students_admission_no_key"),)

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    admission_no: Mapped[str] = mapped_column(String(30))
    name: Mapped[str] = mapped_column(Text)
    class_id: Mapped[int] = mapped_column(ForeignKey("classes.id", name="students_class_id_fkey"))
    section: Mapped[str | None] = mapped_column(String(5))
    parent_name: Mapped[str | None] = mapped_column(Text)
    parent_phone: Mapped[str | None] = mapped_column(String(15))
    parent_user_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("users.id", name="students_parent_user_id_fkey")
    )
    category: Mapped[str] = mapped_column(
        String(30), server_default=text("'general'"), default="general"
    )
    status: Mapped[str] = mapped_column(
        String(20), server_default=text("'active'"), default="active"
    )
    created_at: Mapped[datetime] = mapped_column(
        TIMESTAMP(timezone=True), server_default=func.now()
    )
