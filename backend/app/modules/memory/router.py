from hashlib import sha256
import json
from datetime import datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import delete, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.context import current_user
from app.db.models import User, UserMemory
from app.db.session import get_db

router = APIRouter()
Database = Annotated[AsyncSession, Depends(get_db)]


class Key(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")
    kind: Literal["偏好", "事实", "项目背景"]
    name: str = Field(min_length=1, max_length=64)
    updated_at: datetime

    def filters(self):
        return dict(owner_id=current_user.get().id, kind=self.kind, name=self.name, updated_at=self.updated_at)


class Entry(Key):
    value: str = Field(min_length=1, max_length=512)


@router.get("")
async def memories(db: Database) -> list[Entry]:
    rows = await db.scalars(select(UserMemory).filter_by(owner_id=current_user.get().id)
                            .order_by(UserMemory.updated_at.desc(), UserMemory.kind, UserMemory.name))
    return [Entry.model_validate(row, from_attributes=True) for row in rows]


@router.patch("")
async def edit(entry: Entry, db: Database) -> Entry:
    stmt = update(UserMemory).filter_by(**entry.filters()).values(value=entry.value, updated_at=func.now())
    row = await db.scalar(stmt.returning(UserMemory))
    if row is None:
        raise HTTPException(409, "记忆已更改或删除，请刷新列表")
    result = Entry.model_validate(row, from_attributes=True)
    await db.commit()
    return result


@router.delete("", status_code=204)
async def forget(entry: Key, db: Database):
    stmt = delete(UserMemory).filter_by(**entry.filters()).returning(UserMemory.name)
    if await db.scalar(stmt) is None:
        raise HTTPException(409, "记忆已更改或删除，请刷新列表")
    await db.commit()


class Preference(BaseModel):
    enabled: bool


@router.get("/settings")
async def settings(db: Database):
    return {"enabled": await db.scalar(select(User.memory_enabled).where(User.id == current_user.get().id))}


@router.put("/settings")
async def configure(preference: Preference, db: Database):
    await db.execute(update(User).where(User.id == current_user.get().id).values(memory_enabled=preference.enabled))
    await db.commit()
    return preference


class Document(BaseModel):
    text: str
    revision: str


def document(rows):
    data = [(r.kind, r.name, r.value, r.updated_at.isoformat()) for r in rows]
    revision = sha256(json.dumps(data).encode()).hexdigest()
    chunks = sorted((r for r in rows if r.name.startswith("摘要正文·")), key=lambda r: r.name)
    parts = ["".join(r.value for r in chunks)]
    for kind, title in [("偏好", "交流偏好"), ("事实", "关于你"), ("项目背景", "项目背景")]:
        lines = []
        for r in rows:
            if r.kind != kind or r in chunks:
                continue
            if r.name == "回答语言":
                lines.append(f"请用{r.value}回答。")
            elif r.name in ("你的身份", "助手昵称"):
                lines.append(f"我希望你使用「{r.value}」这个称呼。")
            else:
                lines.append(f"{r.name}：{r.value}")
        if lines:
            parts.append("\n".join([title, *lines]))
    return Document(text="\n\n".join(filter(None, parts)), revision=revision)


async def snapshot(db):
    rows = await db.scalars(select(UserMemory).filter_by(owner_id=current_user.get().id)
                            .order_by(UserMemory.updated_at.desc(), UserMemory.kind, UserMemory.name)
                            .with_for_update())
    return document(list(rows))


@router.get("/summary")
async def summary(db: Database):
    return await snapshot(db)


@router.put("/summary")
async def save_summary(body: Document, db: Database):
    owner = current_user.get().id
    await db.scalar(select(User.id).where(User.id == owner).with_for_update())
    previous = await snapshot(db)
    if previous.revision != body.revision:
        raise HTTPException(409, "摘要已更新")
    content = body.text.strip()
    if len(content) > max(32000, len(previous.text)):
        raise HTTPException(422, "摘要过长")
    if content == previous.text:
        return previous
    await db.execute(delete(UserMemory).filter_by(owner_id=owner))
    for i in range(0, len(content), 500):
        db.add(UserMemory(owner_id=owner, kind="事实", name=f"摘要正文·{i // 500 + 1:05}",
                          value=content[i:i + 500]))
    await db.flush()
    result = await snapshot(db)
    await db.commit()
    return result
