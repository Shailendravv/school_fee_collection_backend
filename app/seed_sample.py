"""Load clearly labelled sample data: uv run python -m app.seed_sample --students 50

For development and demos. Every name starts with "Sample", admission numbers with "SAMPLE-",
and the amounts are made-up round numbers. Rows cannot be deleted by the application, so it
refuses to run against production or a database that already holds other students.
Safe to run again.
"""

import argparse
import asyncio
import sys
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal

from sqlalchemy import func, not_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.db import create_engine
from app.models.fees import AcademicYear, FeeHead, FeeStructure, Frequency, SchoolClass
from app.models.student import Student
from app.models.user import Role, User
from app.schemas.fees import (
    AcademicYearCreate,
    AcademicYearUpdate,
    ClassCreate,
    FeeHeadCreate,
    FeeStructureCreate,
)
from app.schemas.invoices import InvoiceGenerate
from app.schemas.students import StudentCreate
from app.schemas.users import UserCreate
from app.services import billing, fees, invoicing, students, users

PREFIX = "SAMPLE-"
YEAR = AcademicYearCreate(label="2026-27", starts_on=date(2026, 4, 1), ends_on=date(2027, 3, 31))
CLASSES = 10
# Transport, Hostel and Admission have no structure: they apply to some students only, which
# bulk billing cannot express yet.
HEADS = {
    "Sample Tuition": Frequency.MONTHLY,
    "Sample Transport": Frequency.MONTHLY,
    "Sample Hostel": Frequency.MONTHLY,
    "Sample Lab": Frequency.QUARTERLY,
    "Sample Exam": Frequency.ANNUAL,
    "Sample Annual": Frequency.ANNUAL,
    "Sample Admission": Frequency.ONE_TIME,
}
STAFF = (
    ("sample.admin@example.test", "Sample Admin", Role.ADMIN),
    ("sample.accountant@example.test", "Sample Accountant", Role.ACCOUNTANT),
    ("sample.cashier@example.test", "Sample Cashier", Role.CASHIER),
)


class Refused(Exception):
    pass


@dataclass
class SeedReport:
    new_students: int = 0
    new_invoices: int = 0
    new_staff: list[tuple[str, str]] = field(default_factory=list)


def check_environment(environment: str) -> None:
    if environment == "production":
        raise Refused("Sample data is never loaded into production.")


def amounts(class_number: int) -> dict[str, Decimal]:
    """Made-up round amounts for one class."""
    chosen = {
        "Sample Tuition": Decimal(1000 + 100 * class_number),
        "Sample Exam": Decimal(200),
        "Sample Annual": Decimal(500),
    }
    if class_number >= 6:
        chosen["Sample Lab"] = Decimal(300)
    return chosen


async def _check_only_sample_students(session: AsyncSession) -> None:
    async with session.begin():
        others = await session.scalar(
            select(func.count())
            .select_from(Student)
            .where(not_(Student.admission_no.startswith(PREFIX, autoescape=True)))
        )
    if others:
        raise Refused(f"This database holds {others} student(s) that are not sample data.")


async def _year(session: AsyncSession) -> AcademicYear:
    async with session.begin():
        year = await session.scalar(select(AcademicYear).where(AcademicYear.label == YEAR.label))
        has_current = await session.scalar(select(AcademicYear.id).where(AcademicYear.is_current))
    if year is None:
        year = await fees.create_year(session, None, YEAR)
    if has_current is None:
        year = await fees.update_year(session, None, year.id, AcademicYearUpdate(is_current=True))
    return year


async def _classes(session: AsyncSession) -> list[SchoolClass]:
    made = []
    for number in range(1, CLASSES + 1):
        name = f"Sample Class {number}"
        async with session.begin():
            row = await session.scalar(select(SchoolClass).where(SchoolClass.name == name))
        if row is None:
            row = await fees.create_class(session, None, ClassCreate(name=name, sort=number))
        made.append(row)
    return made


async def _heads(session: AsyncSession) -> dict[str, FeeHead]:
    made = {}
    for name, frequency in HEADS.items():
        async with session.begin():
            row = await session.scalar(select(FeeHead).where(FeeHead.name == name))
        if row is None:
            data = FeeHeadCreate(name=name, frequency=frequency)
            row = await fees.create_head(session, None, data)
        made[name] = row
    return made


async def _structures(
    session: AsyncSession,
    year: AcademicYear,
    classes: list[SchoolClass],
    heads: dict[str, FeeHead],
) -> None:
    async with session.begin():
        rows = await session.execute(
            select(FeeStructure.class_id, FeeStructure.category, FeeStructure.fee_head_id).where(
                FeeStructure.academic_year_id == year.id
            )
        )
        existing = {tuple(row) for row in rows}
    for number, school_class in enumerate(classes, start=1):
        for name, amount in amounts(number).items():
            for category in ("general", "scholarship"):
                if (school_class.id, category, heads[name].id) in existing:
                    continue
                half = category == "scholarship" and name == "Sample Tuition"
                await fees.create_structure(
                    session,
                    None,
                    FeeStructureCreate(
                        academic_year_id=year.id,
                        class_id=school_class.id,
                        category="scholarship" if category == "scholarship" else "general",
                        fee_head_id=heads[name].id,
                        amount=(amount / 2 if half else amount).quantize(Decimal("0.01")),
                        due_day=10,
                    ),
                )


async def _students(session: AsyncSession, classes: list[SchoolClass], count: int) -> int:
    async with session.begin():
        existing = set(await session.scalars(select(Student.admission_no)))
    created = 0
    for number in range(1, count + 1):
        admission_no = f"{PREFIX}{number:04d}"
        if admission_no in existing:
            continue
        await students.create(
            session,
            None,
            StudentCreate(
                admission_no=admission_no,
                name=f"Sample Student {number:03d}",
                class_id=classes[(number - 1) % len(classes)].id,
                section="A" if number % 2 else "B",
                parent_name=f"Sample Parent {number:03d}",
                parent_phone=f"+91000000{number:04d}",
                category="scholarship" if number % 7 == 0 else "general",
            ),
        )
        created += 1
    return created


def billed_months(today: date) -> list[str]:
    """The first month (annual fees), last month (overdue) and this month, inside the year."""
    months = {f"{YEAR.starts_on:%Y-%m}"}
    previous = date(today.year - (today.month == 1), (today.month - 2) % 12 + 1, 1)
    for day in (previous, today):
        if YEAR.starts_on <= day <= YEAR.ends_on:
            months.add(f"{day:%Y-%m}")
    return sorted(months)


async def _staff(session: AsyncSession) -> list[tuple[str, str]]:
    created = []
    for email, name, role in STAFF:
        async with session.begin():
            exists = await session.scalar(select(User.id).where(User.email == email))
        if exists is None:
            data = UserCreate(email=email, full_name=name, role=role)
            _, password = await users.create_user(session, None, data)
            created.append((email, password))
    return created


async def seed(session: AsyncSession, students: int, today: date) -> SeedReport:
    await _check_only_sample_students(session)
    year = await _year(session)
    classes = await _classes(session)
    await _structures(session, year, classes, await _heads(session))
    report = SeedReport(new_students=await _students(session, classes, students))
    for period in billed_months(today):
        result = await invoicing.generate(
            session, None, InvoiceGenerate(academic_year_id=year.id, period_key=period)
        )
        report.new_invoices += result.created
    report.new_staff = await _staff(session)
    return report


async def _run(count: int) -> SeedReport:
    settings = get_settings()
    check_environment(settings.environment)
    engine = create_engine(settings.database_url)
    try:
        async with AsyncSession(engine, expire_on_commit=False) as session:
            return await seed(session, count, billing.today_in_india())
    finally:
        await engine.dispose()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m app.seed_sample")
    parser.add_argument("--students", type=int, default=50, choices=range(1, 5001), metavar="N")
    args = parser.parse_args(argv)

    # psycopg's async mode cannot run on Windows' default event loop.
    factory = asyncio.SelectorEventLoop if sys.platform == "win32" else None
    try:
        report = asyncio.run(_run(args.students), loop_factory=factory)
    except Refused as error:
        sys.stderr.write(f"{error}\n")
        return 1
    sys.stdout.write(
        f"Sample data ready: {report.new_students} new students, "
        f"{report.new_invoices} new invoices.\n"
    )
    for email, password in report.new_staff:
        sys.stdout.write(f"  {email}  temporary password (shown once): {password}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
