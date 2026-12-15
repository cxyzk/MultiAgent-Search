"""SSE 长连接冒烟：验证「提交任务 → 流式推 token/reasoning/result」真能跑通。

为什么不用 pytest：
httpx 的 ASGITransport 没法流式读取"永不结束"的响应（client.stream 会一直等
ASGI 应用完成），所以长连接这一段只能对着真的在跑的服务验证。
单测覆盖的是生成器和队列语义，见 tests/test_sse.py。

用法（先在另一个终端起服务）：
    python run.py
    python scripts/sse_smoke.py                     # 默认问一句天气
    python scripts/sse_smoke.py "帮我查下知识库里有什么"
"""
import asyncio
import sys

import httpx

BASE = "http://127.0.0.1:8001"


async def main(query: str) -> None:
    async with httpx.AsyncClient(base_url=BASE, timeout=120) as client:
        r = await client.post("/api/task", json={"query": query})
        r.raise_for_status()
        task = r.json()
        async with client.stream("GET", f"/api/events/{task['session_id']}",
                                 params={"first_task": task["task_id"]}) as resp:
            print("提交:", task)
            async for line in resp.aiter_lines():
                if not line.startswith("data: "):
                    continue
                msg = line[len("data: "):]
                print("<<", msg)
                if '"type": "result"' in msg or '"type": "error"' in msg:
                    break


if __name__ == "__main__":
    q = sys.argv[1] if len(sys.argv) > 1 else "北京现在的天气如何"
    asyncio.run(main(q))
