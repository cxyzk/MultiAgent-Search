"""每个 SSE 连接独享一个队列，同一会话共享事件。"""
import asyncio
import json
from collections import defaultdict
from contextlib import aclosing
from dataclasses import dataclass, field
from time import monotonic


@dataclass
class StreamCheckpoint:
    """复用生成任务的输出缓冲区。仅重连时拼接，不缓存子图上下文。"""
    task_id: str
    answer: list[str] = field(default_factory=list)
    reasoning: list[str] = field(default_factory=list)
    citations: dict[int, dict] = field(default_factory=dict)

    def snapshot(self) -> dict:
        return {
            "type": "checkpoint", "task_id": self.task_id,
            "content": "".join(self.answer), "reasoning": "".join(self.reasoning),
            "citations": list(self.citations.values()),
        }


class SSEService:
    def __init__(self):
        self.sse_queues: dict[str, set[asyncio.Queue]] = defaultdict(set)
        self.checkpoints: dict[str, StreamCheckpoint] = {}

        self._pending: dict[tuple[str, str], list[dict]] = {}

    def buffer_first_turn(self, session_id: str, task_id: str):
        # 首次 POST 与建立 SSE 之间暂存事件，放弃连接时自动释放。
        key = (session_id, task_id)
        self._pending[key] = []
        asyncio.get_running_loop().call_later(60, self._pending.pop, key, None)

    async def generate(self, session_id: str, first_task: str | None = None):
        queue = asyncio.Queue(maxsize=200)
        clients = self.sse_queues[session_id]
        clients.add(queue)
        pending = self._pending.pop((session_id, first_task), None) if first_task else None
        try:
            # 注册队列与拍快照之间不能让出事件循环，否则后续增量会重复。
            snapshot = None
            if pending is None and session_id in self.checkpoints:
                snapshot = self.checkpoints[session_id].snapshot()
            yield ": connected\n\n"  # ★ 必须放在 try 里：客户端"连上就断开"时 aclose
            #   会把 GeneratorExit 抛在挂起点，写在 try 外的话 finally 不会执行，
            #   队列就永久残留在注册表里。
            if pending is not None:
                for event in pending:
                    yield f"data: {json.dumps(event, ensure_ascii=False)}\n\n"
                pending.clear()
            elif first_task:
                yield "event: sync\ndata: {}\n\n"
            if snapshot is not None:
                yield f"data: {json.dumps(snapshot, ensure_ascii=False)}\n\n"
                del snapshot
            while True:
                try:
                    # 15 秒没有事件就发一个注释行保活（SSE 的"心跳"）
                    payload = await asyncio.wait_for(queue.get(), timeout=15)
                except asyncio.TimeoutError:
                    yield ": keepalive\n\n"
                    continue
                yield f"data: {json.dumps(payload, ensure_ascii=False)}\n\n"
        finally:
            clients.discard(queue)
            if not clients:
                self.sse_queues.pop(session_id, None)

    async def authorized_events(self, session_id: str, auth, claims, first_task: str | None = None):
        check_at = monotonic() + 2
        async with aclosing(self.generate(session_id, first_task)) as stream:
            async for event in stream:
                if monotonic() >= check_at:
                    if not await auth.lookup(claims):
                        yield "event: expired\ndata: {}\n\n"
                        return
                    check_at = monotonic() + 2
                yield event

    async def push(self, session_id: str, payload: dict) -> None:
        if payload["type"] == "citations":
            current = self.checkpoints.get(session_id)
            if current and current.task_id == payload.get("task_id"):
                for item in payload["items"]:
                    current.citations.setdefault(item["chunk_id"], item)
        key = (session_id, payload.get("task_id"))
        pending = self._pending.get(key)
        if pending is not None:
            if pending and payload["type"] in ("token", "reasoning") and pending[-1]["type"] == payload["type"]:
                pending[-1]["delta"] += payload["delta"]
            else:
                pending.append(payload.copy())
        for queue in self.sse_queues.get(session_id, ()):
            # 慢连接优先保留最新事件，尤其是最终结果。
            if queue.full():
                queue.get_nowait()
            queue.put_nowait(payload)


sse_service = SSEService()
