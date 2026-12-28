from pydantic import BaseModel, Field


class SkillItem(BaseModel):
    name: str
    description: str
    path: str


class SkillCapabilities(BaseModel):
    enabled: bool
    dir: str
    items: list[SkillItem]


class CapabilitiesResponse(BaseModel):
    skills: SkillCapabilities


class LoadSkillArgs(BaseModel):
    """load_skill 的参数。"""

    name: str = Field(description="技能名，必须是 system prompt 的技能清单里出现过的 name")
