"""Builders for fee-setup rows, written through the ORM as the application role."""

import itertools
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Any

from sqlalchemy.ext.asyncio import AsyncConnection, AsyncSession

from app.models.base import Base
from app.models.fees import AcademicYear, FeeHead, FeeStructure, Frequency, SchoolClass
from app.models.invoice import StudentInvoice, StudentInvoiceLine
from app.models.student import Student

_serial = itertools.count(1)


@dataclass
class School:
    connection: AsyncConnection

    async def save[T: Base](self, row: T) -> T:
        async with (
            AsyncSession(
                bind=self.connection,
                expire_on_commit=False,
                join_transaction_mode="create_savepoint",
            ) as session,
            session.begin(),
        ):
            session.add(row)
        return row

    async def year(self, **fields: Any) -> AcademicYear:
        values: dict[str, Any] = {
            "label": f"T{next(_serial):05d}",
            "starts_on": date(2026, 4, 1),
            "ends_on": date(2027, 3, 31),
        }
        return await self.save(AcademicYear(**(values | fields)))

    async def school_class(self, **fields: Any) -> SchoolClass:
        values: dict[str, Any] = {"name": f"Test Class {next(_serial)}", "sort": 1}
        return await self.save(SchoolClass(**(values | fields)))

    async def head(self, frequency: Frequency = Frequency.MONTHLY, **fields: Any) -> FeeHead:
        values: dict[str, Any] = {"name": f"Test Head {next(_serial)}", "frequency": frequency}
        return await self.save(FeeHead(**(values | fields)))

    async def structure(
        self,
        year: AcademicYear,
        school_class: SchoolClass,
        head: FeeHead,
        amount: str = "1000.00",
        **fields: Any,
    ) -> FeeStructure:
        values: dict[str, Any] = {"due_day": 10, "category": "general"}
        return await self.save(
            FeeStructure(
                academic_year_id=year.id,
                class_id=school_class.id,
                fee_head_id=head.id,
                amount=Decimal(amount),
                **(values | fields),
            )
        )

    async def student(self, school_class: SchoolClass, **fields: Any) -> Student:
        n = next(_serial)
        values: dict[str, Any] = {
            "admission_no": f"TEST-{n:05d}",
            "name": f"Test Student {n}",
            "class_id": school_class.id,
        }
        return await self.save(Student(**(values | fields)))

    async def invoice(
        self,
        student: Student,
        year: AcademicYear,
        *amounts: str,
        period_key: str = "2026-04",
    ) -> tuple[StudentInvoice, list[StudentInvoiceLine]]:
        """An invoice with one fee line per amount."""
        total = sum((Decimal(amount) for amount in amounts), Decimal("0.00"))
        invoice = await self.save(
            StudentInvoice(
                student_id=student.id,
                academic_year_id=year.id,
                period_key=period_key,
                due_date=date.fromisoformat(f"{period_key}-10"),
                subtotal=total,
                total_amount=total,
            )
        )
        lines = [
            await self.save(
                StudentInvoiceLine(
                    invoice_id=invoice.id,
                    description=f"Sample fee {number}",
                    amount=Decimal(amount),
                )
            )
            for number, amount in enumerate(amounts, start=1)
        ]
        return invoice, lines
