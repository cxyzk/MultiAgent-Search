"""个人记忆管理、摘要渲染与版本冲突处理。"""
import json
from hashlib import sha256

from app.db.session import transaction
from .repositories.personal import PersonalMemoryRepository
from .schemas import Document, Entry, Key


class MemoryConflict(Exception):
    pass


class SummaryTooLong(Exception):
    pass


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
    return Document(
        text="\n\n".join(filter(None, parts)), revision=revision,
        updated_at=max((r.updated_at for r in rows), default=None),
    )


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
            # 与 Agent 修改记忆采用一致的加锁顺序，空列表也要锁住账号。
            await self.repo.enabled(lock=True)
            previous = document(await self.repo.entries(lock=True))
            if previous.revision != body.revision:
                raise MemoryConflict("摘要已更新")
            content = body.text.strip()
            if len(content) > max(32000, len(previous.text)):
                raise SummaryTooLong("摘要过长")
            if content == previous.text:
                return previous
            await self.repo.replace_all([
                ("事实", f"摘要正文·{i // 500 + 1:05}", content[i:i + 500])
                for i in range(0, len(content), 500)
            ])
            return await self.summary()
