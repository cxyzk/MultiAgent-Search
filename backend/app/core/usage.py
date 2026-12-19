"""LLM 调用用量：记录 + 汇总。原则：记录失败绝不能拖垮主流程。"""
import logging
import asyncio
import time
from uuid import uuid4
import httpx
from openai import APIConnectionError, APITimeoutError

from sqlalchemy import func, select

from app.core.config import settings
from app.core.context import current_task, current_user
from app.db.models import LlmCall
from app.db.session import SessionLocal

logger = logging.getLogger(__name__)


async def record_llm_call(*, agent_name: str, usage, latency_ms: int, call_id=None,
                          attempt=1, status="success", error=None) -> None:
    """记录一次调用。usage 可能为 None（部分服务商流式不返回），记 0 即可。"""
    try:
        ctx = current_task.get() or {}
        prompt_tokens = int(getattr(usage, "prompt_tokens", 0) or 0) if usage else 0
        completion_tokens = int(getattr(usage, "completion_tokens", 0) or 0) if usage else 0
        hits = getattr(usage, "prompt_cache_hit_tokens", None)
        if hits is None:
            hits = getattr(getattr(usage, "prompt_tokens_details", None), "cached_tokens", 0)
        cache_hit_tokens = max(0, min(prompt_tokens, int(hits or 0)))

        reasoning_tokens = 0
        details = getattr(usage, "completion_tokens_details", None) if usage else None
        if details is not None:
            reasoning_tokens = int(getattr(details, "reasoning_tokens", 0) or 0)

        async with SessionLocal() as db:
            db.add(LlmCall(
                owner_id=current_user.get().id,
                session_id=ctx.get("session_id"),
                task_id=ctx.get("task_id"),
                agent_name=agent_name,
                model=settings.llm_model,
                call_id=call_id or uuid4().hex, attempt=attempt, status=status,
                error_type=type(error).__name__ if error else None,
                http_status=getattr(error, "status_code", None),
                usage_known=usage is not None,
                prompt_tokens=prompt_tokens,
                completion_tokens=completion_tokens,
                cache_hit_tokens=cache_hit_tokens,
                reasoning_tokens=reasoning_tokens,
                latency_ms=latency_ms,
            ))
            await db.commit()

        if error is not None:
            return
        logger.info(
            "[llm] agent=%s prompt=%d completion=%d cache_hit=%d reasoning=%d latency=%dms",
            agent_name, prompt_tokens, completion_tokens,
            cache_hit_tokens, reasoning_tokens, latency_ms,
        )
    except Exception as e:          # 观测失败不影响业务
        logger.warning("记录 LLM 用量失败: %s", e)


async def summarize_task_usage(task_id: str) -> dict:
    """按任务汇总（给 result 事件用）"""
    async with SessionLocal() as db:
        row = (await db.execute(
            select(
                func.count(LlmCall.id),
                func.coalesce(func.sum(LlmCall.prompt_tokens), 0),
                func.coalesce(func.sum(LlmCall.completion_tokens), 0),
                func.coalesce(func.sum(LlmCall.cache_hit_tokens), 0),
                func.coalesce(func.sum(LlmCall.latency_ms), 0),
            ).where(LlmCall.task_id == task_id, LlmCall.status == "success")
        )).one()
        # 只统计"有思考"的调用耗时：前端"已思考（用时 N 秒）"用它，不含工具等待
        reasoning_latency_ms = (await db.execute(
            select(func.coalesce(func.sum(LlmCall.latency_ms), 0))
            .where(LlmCall.task_id == task_id, LlmCall.reasoning_tokens > 0)
        )).scalar_one()

    calls, prompt_tokens, completion_tokens, cache_hit_tokens, latency_ms = row
    return {
        "calls": calls,
        "prompt_tokens": prompt_tokens,
        "completion_tokens": completion_tokens,
        "total_tokens": prompt_tokens + completion_tokens,
        "cache_hit_tokens": cache_hit_tokens,
        "llm_latency_ms": latency_ms,
        "reasoning_latency_ms": reasoning_latency_ms,
    }


async def run_recorded(agent_name, request, *, timeout=None, retries=2):
    """Retry only connection setup, never restart a stream."""
    call_id = uuid4().hex
    for attempt in range(1, retries + 2):
        start = time.perf_counter()
        state = {"started": False, "usage": None}
        try:
            result = await request(state)
        except (Exception, asyncio.CancelledError) as exc:
            cancelled = isinstance(exc, asyncio.CancelledError)
            timed_out = isinstance(exc, (TimeoutError, APITimeoutError, httpx.TimeoutException))
            if cancelled and timeout is not None and timeout.expired():
                timed_out = True
            status = "timeout" if timed_out else "cancelled" if cancelled else "failed"
            elapsed = int((time.perf_counter() - start) * 1000)
            cause = exc.__cause__ or exc
            logger.warning("模型请求 agent=%s task=%s call=%s attempt=%d status=%s error=%s cause=%s http=%s ms=%d",
                           agent_name, (current_task.get() or {}).get("task_id"), call_id, attempt, status,
                           type(exc).__name__, type(cause).__name__, getattr(exc, "status_code", None), elapsed)
            await record_llm_call(agent_name=agent_name, usage=state["usage"], latency_ms=elapsed,
                                  call_id=call_id, attempt=attempt, status=status, error=exc)
            # SDK wraps read timeouts and early disconnects as APIConnectionError subclasses.
            connection = isinstance(exc, (APIConnectionError, httpx.NetworkError,
                                           httpx.RemoteProtocolError, httpx.TimeoutException))
            if cancelled or state["started"] or attempt > retries or not connection:
                raise
            await asyncio.sleep(attempt)
        else:
            await record_llm_call(agent_name=agent_name, usage=state["usage"],
                                  latency_ms=int((time.perf_counter() - start) * 1000),
                                  call_id=call_id, attempt=attempt)
            return result
