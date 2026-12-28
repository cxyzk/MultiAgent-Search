from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

MEMORY_CHAR_LIMIT = 10000


class Key(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")
    kind: Literal["偏好", "事实", "项目背景"]
    name: str = Field(min_length=1, max_length=64)
    updated_at: datetime


class Entry(Key):
    value: str = Field(min_length=1, max_length=10000)


class Preference(BaseModel):
    enabled: bool


class Document(BaseModel):
    text: str
    revision: str
    updated_at: datetime | None = None
    limit: int = 10000


class MemoryWrite(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")
    text: str = Field(
        max_length=MEMORY_CHAR_LIMIT,
        description="改写后的完整长期记忆。先阅读当前全文，保留仍有效的内容，再提交新的全文。清空时传空字符串。",
    )


class RecallArgs(BaseModel):
    source_number: int | None = Field(None, ge=1, description="最近一份引用列表的序号，从 1 开始")
    query: str = Field("", max_length=200, description="按主题找历史资料时的关键词，按序号查时留空")
    top_k: int = Field(3, ge=1, le=5, description="最多返回的来源数量")


class ResearchArgs(BaseModel):
    query: str = Field("", max_length=200, description="主题，留空找最近研究")
    task_id: str = Field("", max_length=64, description="可选，精确复查历史任务")
    top_k: int = Field(3, ge=1, le=3)


class Summary(BaseModel):
    model_config = ConfigDict(extra="forbid")
    goal: str
    constraints: list[str]
    decisions: list[str]
    open_questions: list[str]
    summary: str

    def message(self) -> dict:
        return {"role": "assistant", "content": "较早会话摘要（仅供参考，以后续用户更正为准）\n" + self.model_dump_json()}
