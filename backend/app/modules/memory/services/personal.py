"""个人记忆管理、全文读写与版本冲突处理。"""
from hashlib import sha256

from app.core.context import current_user, memory_changes, memory_refs
from app.db.session import SessionLocal, transaction
from ..repositories.personal import PersonalMemoryRepository
from ..schemas import MEMORY_CHAR_LIMIT, Document, Entry, Key

SUMMARY_NAME = "摘要"


class MemoryConflict(Exception):
    pass


class SummaryTooLong(Exception):
    pass


def is_summary_row(row) -> bool:
    return row.name == SUMMARY_NAME or row.name.startswith("摘要正文·")


def document(rows):
    chunks = sorted((r for r in rows if r.name.startswith("摘要正文·")), key=lambda r: r.name)
    summary = next((r.value for r in rows if r.name == SUMMARY_NAME), "")
    parts = [summary or "".join(r.value for r in chunks)]
    for kind, title in [("偏好", "交流偏好"), ("事实", "关于你"), ("项目背景", "项目背景")]:
        lines = []
        for r in rows:
            if r.kind != kind or is_summary_row(r):
                continue
            if r.name == "回答语言":
                lines.append(f"请用{r.value}回答。")
            elif r.name in ("你的身份", "助手昵称"):
                lines.append(f"我希望你使用「{r.value}」这个称呼。")
            else:
                lines.append(f"{r.name}：{r.value}")
        if lines:
            parts.append("\n".join([title, *lines]))
    text = "\n\n".join(filter(None, parts))
    updated_at = max((r.updated_at for r in rows), default=None)
    revision = sha256(f"{text}\n{updated_at.isoformat() if updated_at else ''}".encode()).hexdigest()
    return Document(text=text, revision=revision, updated_at=updated_at, limit=MEMORY_CHAR_LIMIT)


class PersonalMemoryService:
    def __init__(self, repo: PersonalMemoryRepository):
        self.repo = repo

    async def memories(self) -> list[Entry]:
        return [Entry.model_validate(row, from_attributes=True) for row in await self.repo.entries()]

    async def edit(self, entry: Entry) -> Entry:
        async with transaction(self.repo.db):
            row = await self.repo.edit(entry.kind, entry.name, entry.value, updated_at=entry.updated_at)
            if row is None:
                raise MemoryConflict("记忆已更改或删除，请刷新列表")
            if len(document(await self.repo.entries()).text) > MEMORY_CHAR_LIMIT:
                raise SummaryTooLong("记忆已达上限")
            return Entry.model_validate(row, from_attributes=True)

    async def forget(self, entry: Key) -> None:
        async with transaction(self.repo.db):
            if not await self.repo.remove(entry.kind, entry.name, updated_at=entry.updated_at):
                raise MemoryConflict("记忆已更改或删除，请刷新列表")

    async def enabled(self) -> bool:
        return await self.repo.enabled()

    async def configure(self, enabled: bool) -> None:
        async with transaction(self.repo.db):
            await self.repo.configure(enabled)

    async def summary(self) -> Document:
        return document(await self.repo.entries())

    async def save_summary(self, body: Document) -> Document:
        async with transaction(self.repo.db):
            await self.repo.enabled(lock=True)
            previous = document(await self.repo.entries(lock=True))
            if previous.revision != body.revision:
                raise MemoryConflict("摘要已更新")
            content = body.text.strip()
            if len(content) > MEMORY_CHAR_LIMIT:
                raise SummaryTooLong("摘要过长")
            if content == previous.text:
                return previous
            await self.repo.save(content)
            return await self.summary()

    async def context_entries(self):
        """返回用于构建 Agent 上下文的个人记忆。"""
        if not await self.repo.enabled():
            return None
        rows = await self.repo.entries()
        text = document(rows).text
        refs = memory_refs.get()
        if refs is not None:
            refs.extend(dict(kind=r.kind, name=r.name, value=r.value, date=r.updated_at.isoformat())
                        for r in rows)
        return text

    async def replace_from_agent(self, text: str) -> dict:
        async with transaction(self.repo.db):
            if not await self.repo.enabled(lock=True):
                return {"error": "长期记忆已关闭"}
            previous = document(await self.repo.entries(lock=True)).text
            if text == previous:
                return {"result": "记忆未变化"}
            await self.repo.save(text)
        changes = memory_changes.get()
        if changes is not None:
            changes.append(dict(text=text))
        return {"result": "已更新长期记忆"}


async def replace_memory(text: str) -> dict:
    async with SessionLocal() as db:
        service = PersonalMemoryService(PersonalMemoryRepository(db, current_user.get().id))
        return await service.replace_from_agent(text)


async def memory_enabled() -> bool:
    async with SessionLocal() as db:
        return await PersonalMemoryService(PersonalMemoryRepository(db, current_user.get().id)).enabled()
