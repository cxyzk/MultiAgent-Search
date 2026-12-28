from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.context import current_user
from app.db.session import transaction
from app.modules.agent.tool_markup import clean_tool_text
from app.modules.memory.service import recent_history
from .repositories.message import MessageRepository
from .repositories.session import SessionRepository

USER_STOPPED = "已停止"


class SessionNotFound(Exception):
    pass


class SessionService:
    def __init__(self, db: AsyncSession):
        self.db = db
        self.sessions = SessionRepository(db, current_user.get().id)
        self.messages = MessageRepository(db)

    async def exists(self, session_id: str) -> bool:
        return await self.sessions.exists(session_id)

    async def ensure_session(self, session_id: str, title: str = "") -> None:
        async with transaction(self.db):
            await self.sessions.ensure(session_id, title[:60])

    async def append(self, session_id: str, role: str, content: str = "",
                     task_id: str | None = None, tool_calls: list[dict] | None = None,
                     tool_call_id: str | None = None) -> None:
        async with transaction(self.db):
            if not await self.sessions.touch(session_id):
                raise SessionNotFound(session_id)
            self.messages.add(session_id, role, content, task_id,
                              tool_calls=tool_calls, tool_call_id=tool_call_id)

    async def get_history(self, session_id: str, limit: int | None = None) -> list[dict]:
        """倒序读取已完成的问答，旧数据缺少 task_id 时按相邻角色配对。"""
        messages, _ = await recent_history(self.db, session_id, settings.agent_history_tokens, limit)
        return messages

    async def list_sessions(self) -> list[dict]:
        """侧边栏：最近聊的排前面"""
        return [dict(row) for row in await self.sessions.list_recent()]

    async def list_messages(self, session_id: str) -> list[dict]:
        rows = await self.messages.list_visible(session_id, self.sessions.owner_id)
        result: list[dict] = []
        for role, content, created_at, reasoning, usage_json, task_error, task_id, has_trace in rows:
            # 兼容修复前保存的异常回答，不修改原始记录或用户输入。
            if role == "assistant":
                content = clean_tool_text(content)
                if not content.strip():
                    content = "这次回答生成异常，请重新提问。"
                if reasoning:
                    reasoning = clean_tool_text(reasoning)
            item = {"role": role, "content": content, "created_at": created_at}
            if task_id:
                item["task_id"] = task_id
            if role == "user" and has_trace:
                item["has_trace"] = True
            if reasoning:
                item["reasoning"] = reasoning
            if usage_json:
                item["usage"] = usage_json
            if role == "assistant" and task_error == USER_STOPPED:
                item["stopped"] = True
            result.append(item)
        return result

    async def delete_session(self, session_id: str) -> None:
        async with transaction(self.db):
            await self.sessions.delete(session_id)

    async def rename_session(self, session_id: str, title: str) -> str | None:
        async with transaction(self.db):
            return await self.sessions.rename(session_id, title[:30])
