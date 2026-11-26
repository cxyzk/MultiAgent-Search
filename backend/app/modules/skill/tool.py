"""load_skill 工具：模型看到清单后，用这个工具把正文拉进上下文。"""
from __future__ import annotations

from pydantic import BaseModel, Field

from app.core.tool_schema import tool_schema
from .loader import skill_registry


class LoadSkillArgs(BaseModel):
    """load_skill 的参数。"""

    name: str = Field(description="技能名，必须是 system prompt 的技能清单里出现过的 name")


LOAD_SKILL_TOOL_SCHEMA = tool_schema(
    "load_skill",
    "加载一个技能包，返回它的完整执行方法（步骤、模板、约束）。"
    "system prompt 里列出了所有可用技能的 name 和用途；"
    "判断这次任务匹配某个技能时，先调用本工具拿到正文，再按其中步骤执行。",
    LoadSkillArgs,
)


async def load_skill(name: str) -> dict:
    skill = skill_registry.get(name)
    if skill is None:
        # 把可用清单回给模型，它就能自己纠错重试，而不是卡死
        return {
            "error": f"没有名为 {name} 的技能",
            "available": [s.name for s in skill_registry.all()],
        }
    return {
        "name": skill.name,
        "description": skill.description,
        "instructions": skill.body,
    }
