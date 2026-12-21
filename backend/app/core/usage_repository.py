"""模型调用记录的持久化和任务级统计。"""
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import LlmCall


class UsageRepository:
    def __init__(self, db: AsyncSession):
        self.db = db

    def add(self, **fields) -> None:
        self.db.add(LlmCall(**fields))

    async def totals(self, task_id: str):
        # 用量只累计成功请求，思考耗时沿用所有产生过推理 token 的尝试。
        success = LlmCall.status == "success"
        stmt = select(
            func.count(LlmCall.id).filter(success),
            func.coalesce(func.sum(LlmCall.prompt_tokens).filter(success), 0),
            func.coalesce(func.sum(LlmCall.completion_tokens).filter(success), 0),
            func.coalesce(func.sum(LlmCall.cache_hit_tokens).filter(success), 0),
            func.coalesce(func.sum(LlmCall.latency_ms).filter(success), 0),
            func.coalesce(func.sum(LlmCall.latency_ms).filter(LlmCall.reasoning_tokens > 0), 0),
        ).where(LlmCall.task_id == task_id)
        return (await self.db.execute(stmt)).one()
