from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class Key(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")
    kind: Literal["偏好", "事实", "项目背景"]
    name: str = Field(min_length=1, max_length=64)
    updated_at: datetime


class Entry(Key):
    value: str = Field(min_length=1, max_length=512)


class Preference(BaseModel):
    enabled: bool


class Document(BaseModel):
    text: str
    revision: str
    updated_at: datetime | None = None
