"""Create the administrator or an ordinary user from a trusted local terminal."""
import argparse
import asyncio
from getpass import getpass

from pydantic import TypeAdapter, ValidationError
from sqlalchemy import select

from app.db.models import User
from app.db.session import SessionLocal, engine

from .passwords import hasher
from .schemas import AccountEmail


async def create():
    parser = argparse.ArgumentParser()
    parser.add_argument("role", choices=["admin", "user"])
    args = parser.parse_args()
    try:
        email = TypeAdapter(AccountEmail).validate_python(input("邮箱: "))
    except ValidationError:
        raise SystemExit("邮箱格式无效") from None
    name = input("昵称: ").strip() or ("管理员" if args.role == "admin" else email.split("@")[0])
    password = getpass("密码（至少 9 位）: ")
    if not 9 <= len(password) <= 256 or password != getpass("确认密码: "):
        raise SystemExit("密码长度不符或确认不一致")
    async with SessionLocal.begin() as db:
        if await db.scalar(select(User.id).where(User.email == email)):
            raise SystemExit("邮箱已存在")
        if args.role == "admin":
            user = await db.scalar(select(User).where(User.role == "admin").with_for_update())
            if not user or user.password_hash:
                raise SystemExit("管理员已设置或缺少迁移")
        else:
            user = User(role="user")
            db.add(user)
        user.email = email
        user.display_name = name[:64]
        user.password_hash = hasher.hash(password)
        user.is_active = True
    print("账号已创建")


async def main():
    try:
        await create()
    finally:
        await engine.dispose()


if __name__ == "__main__":
    asyncio.run(main())
