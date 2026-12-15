from pydantic import BaseModel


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
