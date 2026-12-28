"""Agent 工具：改写账号长期记忆。"""
import re

from app.core.tool_schema import tool_schema
from ..schemas import MEMORY_CHAR_LIMIT, MemoryWrite
from ..services.personal import replace_memory


MEMORY_SCHEMA = tool_schema(
    "manage_memory",
    "根据与用户的对话改写账号长期记忆全文。先阅读当前记忆，再提交更新后的完整文本。",
    MemoryWrite,
)


def memory_tool(query: str):
    async def manage_memory(**kwargs):
        item = MemoryWrite(**kwargs)
        if re.search(r"不要记住|不用记|不要保存|别记住|别保存|不要删除", query):
            return {"error": "用户要求本轮不要改记忆"}
        if len(item.text) > MEMORY_CHAR_LIMIT:
            return {"error": "记忆已达上限"}
        return await replace_memory(item.text)

    return manage_memory
