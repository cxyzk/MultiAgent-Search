"""查询改写：把口语化问题改写成检索友好的短查询，提升召回。

设计：
- 只在 kb_search 工具入口做一次（不是每次检索都调），成本可控
- 任何失败都降级为 [原问题]，绝不阻塞检索
"""
import json
import logging
import re
from contextlib import nullcontext

import httpx

from app.core.agent_budget import ModelBudgetExceeded, current_budget
from app.core.config import settings
from app.core.llm import get_llm_client
from app.core.usage import run_recorded
from ..prompts import QUERY_REWRITE_PROMPT

logger = logging.getLogger(__name__)

# 改写是"锦上添花"，失败就该立刻降级。而 SDK 默认 read 超时 600s + 重试 2 次，
# 最坏能把 kb_search 卡半小时——所以派生一个短超时、不重试的实例。
# with_options 复用同一个 httpx client，不会新建连接池。
_REWRITE_TIMEOUT = httpx.Timeout(10.0, connect=3.0)


def needs_rewrite(query: str) -> bool:
    """短关键词、明确的单问直接检索。只对冗长或含糊的表达尝试改写。"""
    return (len(query) > 60
            or bool(re.search(r"之前说的|那个|这种情况|怎么回事|来着|顺便|另外", query))
            or len(re.findall(r"[?？]", query)) > 1)


async def rewrite_query(query: str) -> list[str]:
    """返回 1~3 条改写后的查询；任何失败都返回 [原问题]。"""
    try:
        client = get_llm_client().with_options(
            timeout=_REWRITE_TIMEOUT, max_retries=0)
        budget = current_budget.get()
        async with budget.model_call(reserve_final=True) if budget else nullcontext():
            async def send(state):
                result = await client.chat.completions.create(
                    model=settings.llm_model,
                    messages=[
                        {"role": "system", "content": QUERY_REWRITE_PROMPT},
                        {"role": "user", "content": query},
                    ],
                    temperature=0,
                    max_tokens=256,
                )
                state["usage"] = getattr(result, "usage", None)
                return result

            response = await run_recorded("query_rewrite", send, retries=0) if budget else await send({})
        content = (response.choices[0].message.content or "").strip()
        # 模型偶尔会包一层 ```json 围栏，先剥掉
        content = content.removeprefix("```json").removeprefix("```").removesuffix("```").strip()
        queries = json.loads(content)
        if not isinstance(queries, list):
            raise ValueError("改写结果不是数组")
        cleaned = [item.strip() for item in queries if isinstance(item, str) and item.strip()]
        return cleaned[:3] or [query]
    except ModelBudgetExceeded:
        return [query]
    except json.JSONDecodeError:
        # 输出被截断 / 格式跑偏：退化为提取引号内的片段
        found = re.findall(r'"([^"]{2,30})"', content)
        cleaned = [item.strip() for item in found if item.strip()]
        return cleaned[:3] or [query]
    except Exception as e:
        logger.warning("查询改写失败，使用原问题：%s", e)
        return [query]
