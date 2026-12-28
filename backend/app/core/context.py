"""请求级上下文：session_id / task_id 传给深层调用，避免层层传参。"""
from contextvars import ContextVar

from app.db.models import User

# asyncio.create_task 在创建时继承调用者身份；不从请求参数读取用户 ID。
current_user: ContextVar[User] = ContextVar("current_user")

memory_refs: ContextVar[list[dict] | None] = ContextVar("memory_refs", default=None)
memory_changes: ContextVar[list[dict] | None] = ContextVar("memory_changes", default=None)
current_task: ContextVar[dict | None] = ContextVar("current_task", default=None)
