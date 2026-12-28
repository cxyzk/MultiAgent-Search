"""解析回答中的引用链接和工具返回的来源。"""
import json
import re
from html import unescape

from markdown_it import MarkdownIt
from pydantic import HttpUrl, ValidationError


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


def _sources(messages: list) -> dict[str, dict]:
    calls = {}
    found = {}
    for message in messages:
        if message.role == "assistant":
            for call in message.tool_calls or []:
                if isinstance(call, dict) and call.get("id") and isinstance(call.get("function"), dict):
                    calls[call["id"]] = call["function"].get("name")
            continue
        tool = calls.get(message.tool_call_id)
        if tool not in {"search_agent", "tavily_search", "fetch_url"}:
            continue
        try:
            data = json.loads(message.content)
        except ValueError:
            continue
        if not isinstance(data, dict) or data.get("error"):
            continue
        if tool == "fetch_url":
            sources = [data]
        elif tool == "tavily_search":
            sources = data.get("results", [])
        else:  # 旧会话由搜索子智能体返回来源
            sources = data.get("sources", [])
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
