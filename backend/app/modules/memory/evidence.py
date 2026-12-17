"""Resolve web references against saved tool results in the current conversation."""
import json
import re
from html import unescape

from markdown_it import MarkdownIt
from pydantic import BaseModel, Field, HttpUrl, ValidationError
from sqlalchemy import select
from sqlalchemy.orm import load_only

from app.core.context import current_task, current_user
from app.core.tool_schema import tool_schema
from app.db.models import Message, Session, Task
from app.db.session import SessionLocal
from app.modules.knowledge.retrieval.retriever import tokenize

_markdown = MarkdownIt("commonmark")
_heading = re.compile(r"^(?:参考来源|参考资料|参考链接|引用来源|来源|Sources|References)\s*[:：]?$", re.I)
_bare_url = re.compile(r"""https?://[^\s<>"'，。；、）】]+""", re.I)


def _key(url: str) -> str:
    try:
        return str(HttpUrl(unescape(url))).split("#", 1)[0]
    except ValidationError:
        return ""


def reference_urls(answer: str) -> list[str]:
    """Prefer the answer's reference list, falling back to inline links in reading order."""
    if "http" not in answer.lower():
        return []
    inline, references = [], []
    in_references = False
    for block in _markdown.parse(answer):
        if block.type == "heading_open":
            in_references = False
        if block.type != "inline":
            continue
        if _heading.fullmatch(block.content.strip(" *\n：:")):
            in_references = True
            continue
        linked = False
        for token in block.children or []:
            if token.type == "link_open":
                linked = True
                links = [token.attrGet("href") or ""]
            elif token.type == "link_close":
                linked = False
                continue
            elif token.type == "text" and not linked:
                links = [url.rstrip(".,;:!?") for url in _bare_url.findall(token.content)]
            else:
                continue
            for url in links:
                if _key(url):
                    (references if in_references else inline).append(url)
    return references or list(dict.fromkeys(inline))


class RecallArgs(BaseModel):
    source_number: int | None = Field(None, ge=1, description="最近一份引用列表的序号，从 1 开始")
    query: str = Field("", max_length=200, description="按主题找历史资料时的关键词，按序号查时留空")
    top_k: int = Field(3, ge=1, le=5, description="最多返回的来源数量")


RECALL_EVIDENCE_SCHEMA = tool_schema(
    "recall_evidence", "从当前会话已保存的搜索和网页结果查证历史来源。无需联网。", RecallArgs,
)


def _sources(messages: list[Message]) -> dict[str, dict]:
    calls = {}
    found = {}
    for message in messages:
        if message.role == "assistant":
            for call in message.tool_calls or []:
                if isinstance(call, dict) and call.get("id") and isinstance(call.get("function"), dict):
                    calls[call["id"]] = call["function"].get("name")
            continue
        tool = calls.get(message.tool_call_id)
        if tool not in {"search_agent", "fetch_url"}:
            continue
        try:
            data = json.loads(message.content)
        except ValueError:
            continue
        if not isinstance(data, dict) or data.get("error"):
            continue
        sources = [data] if tool == "fetch_url" else data.get("sources", [])
        if not isinstance(sources, list):
            continue
        for source in sources:
            if not isinstance(source, dict) or not isinstance(source.get("content"), str):
                continue
            url = source.get("url")
            key = _key(url) if isinstance(url, str) else ""
            if not key or not source["content"].strip():
                continue
            found[key] = {
                "url": url, "title": source.get("title", ""), "content": source["content"],
                "published_date": source.get("published_date"),
            }
    return found


async def recall_evidence(source_number: int | None = None, query: str = "", top_k: int = 3) -> dict:
    args = RecallArgs(source_number=source_number, query=query, top_k=top_k)
    session_id = (current_task.get() or {}).get("session_id")
    if not session_id:
        return {"sources": [], "note": "当前没有历史会话"}
    terms = set(tokenize(args.query)) if args.query.strip() and not args.source_number else set()
    candidates = {}
    stmt = (
        select(Message)
        .options(load_only(Message.task_id, Message.role, Message.content, Message.tool_calls,
                           Message.tool_call_id, Message.reference_urls))
        .join(Task, Task.id == Message.task_id)
        .join(Session, Session.id == Task.session_id)
        .where(Session.owner_id == current_user.get().id, Session.id == session_id,
               Message.session_id == session_id, Task.status == "done",
               Message.role.in_(("assistant", "tool")))
        .order_by(Task.created_at.desc(), Task.id, Message.id)
        .execution_options(yield_per=32)
    )
    async with SessionLocal() as db:
        rows = await db.stream_scalars(stmt)
        messages = []
        async for message in rows:
            if messages and messages[-1].task_id != message.task_id:
                messages.clear()
            if message.tool_calls or message.role == "tool":
                messages.append(message)
                continue
            sources = _sources(messages)
            messages.clear()
            if not sources:
                continue
            urls = message.reference_urls
            if urls is None:
                urls = reference_urls(message.content)
            if args.source_number:
                if args.source_number > len(urls):
                    return {"sources": [], "note": "最近的回答没有该序号的引用，请确认来源"}
                url = urls[args.source_number - 1]
                source = sources.get(_key(url))
                if not source:
                    return {"sources": [], "note": "该引用缺少已保存的证据片段", "url": url}
                return {
                    "sources": [source], "source_number": args.source_number,
                    "reference_order": [
                        {"number": i, "url": link, "title": sources.get(_key(link), {}).get("title", "")}
                        for i, link in enumerate(urls, 1)
                    ],
                }
            if not terms and args.query.strip():
                return {"sources": [], "note": "请提供具体的主题关键词"}
            if not terms:
                ordered = [sources[_key(url)] for url in urls if _key(url) in sources]
                return {"sources": (ordered or list(sources.values()))[:args.top_k]}
            for key, source in sources.items():
                text = f"{source['title']} {source['url']} {source['content']}".casefold()
                score = sum(len(term) for term in terms if term in text)
                if score and key not in candidates:
                    candidates[key] = (score, source)
    ranked = sorted(candidates.values(), key=lambda pair: pair[0], reverse=True)
    return {"sources": [source for _, source in ranked[:args.top_k]]}
