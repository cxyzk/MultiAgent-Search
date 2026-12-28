"""从本轮已取得的资料生成独立、无工具的总结请求。"""

import json
from datetime import date

from pydantic import HttpUrl, ValidationError

from app.core.config import settings
from app.modules.memory.utils.context import MESSAGE_OVERHEAD, estimate_tokens
from .prompts import FINAL_ANSWER_PROMPT, render
from .utils.tool_markup import clean_tool_text

_PRIORITY = {"fetch_url": 3, "kb_search": 3, "search_agent": 2, "tavily_search": 1, "recall_evidence": 0}


def _dump(data) -> str:
    return json.dumps(data, ensure_ascii=False, separators=(",", ":"))


def context_full(messages: list[dict], tools: list[dict]) -> bool:
    """历史窗口只限制初始请求，后续还要给最终回答预留空间。"""
    used = estimate_tokens(_dump(messages)) + estimate_tokens(_dump(tools))
    return used + settings.agent_answer_reserve_tokens >= settings.agent_context_tokens


def _excerpt(text: str, limit: int) -> str:
    text = clean_tool_text(text).strip()
    if len(text) <= limit:
        return text
    return text[:limit * 3 // 4] + "…[节选]…" + text[-(limit // 4):]


def _evidence(turn: list[dict]):
    names = {}
    pages = {}
    other = []
    for message in turn:
        if message["role"] == "assistant":
            for call in message.get("tool_calls") or ():
                names[call["id"]] = call["function"]["name"]
            continue
        if message["role"] != "tool":
            continue
        name = names.get(message["tool_call_id"])
        data = json.loads(message["content"])
        if name == "load_skill":
            continue  # 操作说明不是证据
        if name not in _PRIORITY:
            other.append(_excerpt(message["content"], 1500))
            continue
        if not isinstance(data, dict) or data.get("error"):
            other.append("部分资料获取失败")
            continue
        if data.get("limitations"):
            other.append(_excerpt("；".join(data["limitations"]), 240))
        if name == "recall_evidence" and data.get("source_number"):
            other.append(f"历史引用序号 {data['source_number']}")
        rows = [data] if name == "fetch_url" else data.get("results") or data.get("sources") or []
        if not rows:
            other.append("部分检索未找到可引用的资料")
        for row in rows:
            if not isinstance(row, dict) or not isinstance(row.get("content"), str):
                continue
            content = _excerpt(row["content"], 1800 if name == "fetch_url" else 850)
            if not content:
                continue
            priority = _PRIORITY[name]
            item = {"title": _excerpt(str(row.get("title") or ""), 150), "content": content}
            if name == "kb_search":
                item["document"] = True
                key = ("chunk", row.get("chunk_id", content))
            else:
                if name == "recall_evidence":
                    item["historical"] = True
                if row.get("published_date"):
                    item["published_date"] = _excerpt(str(row["published_date"]), 80)
                key = ("text", content)
                if row.get("url"):
                    try:
                        url = HttpUrl(row["url"])
                    except ValidationError:
                        continue
                    if url.username or url.password:
                        continue
                    item["url"] = row["url"]
                    key = ("url", str(url).split("#", 1)[0])
            # 同一网址优先保留网页正文，其次是已筛选的片段。
            if key not in pages or priority > pages[key][0]:
                pages[key] = (priority, item)

    yield from dict.fromkeys(other)
    for _, item in sorted(pages.values(), key=lambda pair: pair[0], reverse=True):
        yield item


def final_request(messages: list[dict]) -> tuple[list[dict], list[str]]:
    """不改写图状态或已保存的证据，只压缩发给模型的副本。"""
    current = max(i for i, msg in enumerate(messages) if msg["role"] == "user")
    prompt = render(FINAL_ANSWER_PROMPT, today=date.today().isoformat())
    payload = {"question": messages[current]["content"], "recent": [], "evidence": []}
    remaining = (settings.agent_context_tokens - settings.agent_answer_reserve_tokens
                 - estimate_tokens(prompt) - estimate_tokens(_dump(payload)) - 2 * MESSAGE_OVERHEAD)
    # 仅选用最近三轮问答，不携带系统消息、账号记忆或本轮调用链。
    history = messages[1:current]
    previous = next((m["content"] for m in history
                     if m["role"] == "assistant" and m["content"].startswith("上次会话")), "")
    if previous:
        payload["previous"] = _excerpt(previous, 500)
        remaining -= estimate_tokens(_dump(payload["previous"]))
    for i in reversed(range(len(history))):
        if history[i]["role"] != "user":
            continue
        pair = {"question": _excerpt(history[i]["content"], 500)}
        if i + 1 < len(history) and history[i + 1]["role"] == "assistant" and not history[i + 1].get("tool_calls"):
            pair["answer"] = _excerpt(history[i + 1]["content"], 350)
        cost = estimate_tokens(_dump(pair)) + 1
        if cost > remaining // 2 or len(payload["recent"]) >= 3:
            break
        payload["recent"].insert(0, pair)
        remaining -= cost

    remaining = min(remaining, settings.agent_tool_reserve_tokens, 6000)
    links = []
    for item in _evidence(messages[current + 1:]):
        cost = estimate_tokens(_dump(item)) + 1
        if cost > remaining:
            continue
        remaining -= cost
        payload["evidence"].append(item)
        if isinstance(item, dict) and item.get("url") and not item.get("historical"):
            links.append(item["url"])
    return [{"role": "system", "content": prompt}, {"role": "user", "content": _dump(payload)}], links


def fallback_answer(links: list[str]) -> str:
    if not links:
        return "本轮未能根据已有资料生成可靠的回答，暂时无法确认结论。"
    lines = ["本轮未能完成资料汇总。以下是检索到的网页，内容尚未核实。"]
    for i, url in enumerate(links[:3], 1):
        lines.append(f"{i}. <{HttpUrl(url)}>")
    return "\n\n".join(lines)
