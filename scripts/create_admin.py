"""Create an admin user (or reset password/promote an existing user to admin).

Example:
    uv run python scripts/create_admin.py \
        --username admin \
        --email admin@example.org \
        --display-name "Admin" \
        --password "StrongPassword123!"
"""

import argparse
import asyncio
import sys
from pathlib import Path

from sqlalchemy import select

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from app.core.security import hash_password
from app.db.session import AsyncSessionLocal
from app.models.user import User, UserRole


async def _upsert_admin(
    username: str,
    email: str,
    display_name: str,
    password: str,
) -> None:
    async with AsyncSessionLocal() as db:
        user = (await db.execute(select(User).where(User.username == username))).scalar_one_or_none()
        if user is None:
            user = User(
                username=username,
                email=email,
                display_name=display_name,
                password_hash=hash_password(password),
                role=UserRole.ADMIN,
                is_active=True,
            )
            db.add(user)
            action = "Created"
        else:
            user.email = email
            user.display_name = display_name
            user.password_hash = hash_password(password)
            user.role = UserRole.ADMIN
            user.is_active = True
            action = "Updated"
        await db.commit()
        await db.refresh(user)
        print(f"{action} admin user: id={user.id} username={user.username!r}")


def main() -> None:
    parser = argparse.ArgumentParser(description="Create or promote an admin user.")
    parser.add_argument("--username", required=True)
    parser.add_argument("--email", required=True)
    parser.add_argument("--display-name", default="Administrator")
    parser.add_argument("--password", required=True)
    args = parser.parse_args()
    if len(args.password) < 8:
        raise SystemExit("Password must be at least 8 characters long.")
    asyncio.run(
        _upsert_admin(
            username=args.username,
            email=args.email,
            display_name=args.display_name,
            password=args.password,
        )
    )


if __name__ == "__main__":
    main()
