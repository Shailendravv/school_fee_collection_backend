"""Create the first admin: uv run python -m app.cli create-admin --email ... --name ...

The temporary password is generated, shown once and must be changed at first sign-in.
"""

import argparse
import asyncio
import sys

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.db import create_engine
from app.core.errors import AppError
from app.models.user import Role
from app.schemas.users import UserCreate
from app.services import users


async def create_admin(session: AsyncSession, email: str, full_name: str) -> str:
    data = UserCreate(email=email, full_name=full_name, role=Role.ADMIN)
    _, password = await users.create_user(session, None, data)
    return password


async def _run(email: str, full_name: str) -> str:
    engine = create_engine(get_settings().database_url)
    try:
        async with AsyncSession(engine, expire_on_commit=False) as session:
            return await create_admin(session, email, full_name)
    finally:
        await engine.dispose()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m app.cli")
    commands = parser.add_subparsers(dest="command", required=True)
    create = commands.add_parser("create-admin", help="create an admin account")
    create.add_argument("--email", required=True)
    create.add_argument("--name", required=True)
    args = parser.parse_args(argv)

    # psycopg's async mode cannot run on Windows' default event loop.
    factory = asyncio.SelectorEventLoop if sys.platform == "win32" else None
    try:
        password = asyncio.run(_run(args.email, args.name), loop_factory=factory)
    except (AppError, ValueError) as error:
        sys.stderr.write(f"{error}\n")
        return 1
    sys.stdout.write(f"Admin created. Temporary password (shown once): {password}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
