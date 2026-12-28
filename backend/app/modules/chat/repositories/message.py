from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import Message, Session, Task, TaskTraceEvent


class MessageRepository:
    def __init__(self, db: AsyncSession):
        self.db = db

    def add(self, session_id: str, role: str, content: str, task_id: str | None = None, *,
            tool_calls: list[dict] | None = None, tool_call_id: str | None = None,
            reasoning: str | None = None) -> None:
        self.db.add(Message(
            session_id=session_id, role=role, content=content, task_id=task_id,
            tool_calls=tool_calls, tool_call_id=tool_call_id, reasoning=reasoning,
        ))

    async def reassign_question(self, session_id: str, last_id: str, task_id: str) -> bool:
        result = await self.db.execute(
            update(Message).where(Message.session_id == session_id, Message.task_id == last_id,
                                  Message.role == "user").values(task_id=task_id)
        )
        return result.rowcount == 1

    async def list_visible(self, session_id: str, owner_id: int):
        stmt = (
            select(Message.role, Message.content, Message.created_at,
                   Message.reasoning, Message.usage_json, Task.error, Message.task_id,
                   select(TaskTraceEvent.task_id)
                   .where(TaskTraceEvent.task_id == Message.task_id).exists())
            .join(Session, Message.session_id == Session.id)
            .outerjoin(Task, Message.task_id == Task.id)
            .where(
                Session.owner_id == owner_id, Message.session_id == session_id,
                Message.role.in_(("user", "assistant")),
                Message.tool_calls.is_(None),
                Message.content != "",
                # 仅隐藏重试后已不再关联提问的旧回答，主动停止的部分回答仍可见。
                Message.task_id.is_(None) | Task.status.not_in(("error", "interrupted")) | Message.task_id.in_(
                    select(Message.task_id).where(Message.session_id == session_id, Message.role == "user")
                ),
            )
            .order_by(Message.id.asc())
        )
        return (await self.db.execute(stmt)).all()

    async def complete_answer(self, task_id: str, reasoning: str | None,
                              usage: dict | None, urls: list[str]) -> None:
        last_id = (select(Message.id)
                   .where(Message.task_id == task_id, Message.role == "assistant")
                   .order_by(Message.id.desc()).limit(1).scalar_subquery())
        await self.db.execute(
            update(Message).where(Message.id == last_id)
            .values(reasoning=reasoning, usage_json=usage, reference_urls=urls)
        )

    async def annotate_last_text_answer(self, task_id: str, reasoning: str | None) -> str | None:
        answer = await self.db.scalar(
            select(Message).where(
                Message.task_id == task_id, Message.role == "assistant",
                Message.tool_calls.is_(None), Message.content != "",
            ).order_by(Message.id.desc()).limit(1)
        )
        if answer is None:
            return None
        answer.reasoning = reasoning
        return answer.content
