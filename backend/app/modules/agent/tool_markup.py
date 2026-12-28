"""隔离模型误写到普通文本中的 DSML。只有 API 的 tool_calls 能触发工具。"""

import re
from collections.abc import Awaitable, Callable

_MARKER = re.compile(r"<[/\\]?[|｜]{1,2}DSML", re.I)
_TAG = re.compile(r"[|｜]{1,2}\s*((?:function_|tool_)?calls|invoke|parameter)\b", re.I)
_PREFIXES = ("<|DSML", "<||DSML", "</|DSML", "</||DSML")


class ToolMarkupError(Exception):
    """模型未返回有效的工具调用或最终回答。"""


def parse_tool_text(text: str) -> tuple[str, bool]:
    """返回可见文本和是否缺少调用后的回答。残缺标签之后的参数也不展示。"""
    start = 0
    parts = []
    while marker := _MARKER.search(text, start):
        parts.append(text[start:marker.start()])
        tag = _TAG.match(text, marker.end())
        if not tag:
            return "".join(parts), True
        closing = re.compile(r"</[|｜]{1,2}DSML[|｜]{1,2}\s*" + tag[1] + r"\s*>", re.I)
        end = closing.search(text, tag.end())
        if not end:
            return "".join(parts), True
        start = end.end()
    tail = text[start:]
    return "".join(parts) + tail, bool(start and not tail.strip())


def clean_tool_text(text: str) -> str:
    return parse_tool_text(text)[0]


class TextStream:
    """普通增量立即转发，只有可能跨分片的标签前缀需要暂存。"""

    def __init__(self, emit: Callable[[str], Awaitable[None]]):
        self.emit = emit
        self.pending = ""
        self.blocked: list[str] = []

    async def __call__(self, delta: str) -> None:
        if self.blocked:
            self.blocked.append(delta)
            return
        text = self.pending + delta
        self.pending = ""
        if marker := _MARKER.search(text):
            self.blocked.append(text[marker.start():])
            text = text[:marker.start()]
        elif (index := text.rfind("<")) >= 0:
            tail = text[index:].replace("｜", "|").replace("\\", "/").upper()
            if any(prefix.startswith(tail) for prefix in _PREFIXES):
                text, self.pending = text[:index], text[index:]
        if text:
            await self.emit(text)

    async def finish(self) -> None:
        tail = clean_tool_text("".join(self.blocked)) if self.blocked else self.pending
        if tail:
            await self.emit(tail)
