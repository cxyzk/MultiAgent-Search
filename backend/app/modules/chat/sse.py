"""每个 SSE 连接独享一个队列，同一会话共享事件。"""
import asyncio
import json
from collections import defaultdict


class SSEService:
    def __init__(self):
        self.sse_queues: dict[str, set[asyncio.Queue]] = defaultdict(set)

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
            yield ": connected\n\n"  # ★ 必须放在 try 里：客户端"连上就断开"时 aclose
            #   会把 GeneratorExit 抛在挂起点，写在 try 外的话 finally 不会执行，
            #   队列就永久残留在注册表里。
            if pending is not None:
                for event in pending:
                    yield f"data: {json.dumps(event, ensure_ascii=False)}\n\n"
                pending.clear()
            elif first_task:
                yield "event: sync\ndata: {}\n\n"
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

    async def push(self, session_id: str, payload: dict) -> None:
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
