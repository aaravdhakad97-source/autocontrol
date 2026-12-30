"""Demo accounts for local development:  npm run seed   (or, from engine/:  python -m app.seed)

Creates these logins if they don't exist yet (it never changes existing accounts):

    admin@demo.test  admin, Ultra plan, 8,000 credits  -> opens /admin
    user@demo.test   regular free account, 50 credits

Their password is SEED_PASSWORD from the environment, or a new random one that is printed once.
They can only sign in while Lumisk answers this computer alone.
It refuses to run when APP_ENV=production, so these logins can never reach a live site.
Plans, providers and models are seeded automatically every time the engine starts.
"""
from __future__ import annotations

import asyncio
import os
import secrets

from sqlalchemy import select

from . import credits
from .config import settings
from .db import SessionLocal, init_db
from .models import User, utcnow
from .routes.common import new_referral_code
from .security import hash_password

def new_password() -> str:
    return secrets.token_urlsafe(15)

ACCOUNTS = (
    {"email": "admin@demo.test", "name": "Demo Admin", "is_admin": True, "plan_id": "ultra", "credits": 8_000},
    {"email": "user@demo.test", "name": "Demo User", "is_admin": False, "plan_id": "free", "credits": 50},
)


async def seed(password: str | None = None) -> list[str]:
    password = password or os.environ.get("SEED_PASSWORD") or new_password()
    if not settings.is_dev:
        raise SystemExit("Refusing to create demo accounts outside development (APP_ENV is 'production').")
    await init_db()
    created: list[str] = []
    async with SessionLocal() as session:
        for spec in ACCOUNTS:
            if await session.scalar(select(User.id).where(User.email == spec["email"])):
                continue
            user = User(
                email=spec["email"], name=spec["name"], password_hash=hash_password(password),
                is_admin=spec["is_admin"], plan_id=spec["plan_id"], referral_code=new_referral_code(),
                last_daily_grant=credits.utc_today(), streak_days=1, signup_ip="127.0.0.1",
                email_verified_at=utcnow(),
            )
            session.add(user)
            await session.flush()
            await credits.grant(session, user.id, spec["credits"], "signup", idem_key=f"seed:{user.id}", note="Demo credits")
            created.append(spec["email"])
        await session.commit()
    return created


def main() -> None:
    password = os.environ.get("SEED_PASSWORD") or new_password()
    created = asyncio.run(seed(password))
    for email in created:
        print(f"created  {email}")
    if created:
        print(f"Log in at http://localhost:3000/login with this password (it isn't saved anywhere): {password}")
    else:
        print("Demo accounts already exist; nothing changed.")


if __name__ == "__main__":
    main()
