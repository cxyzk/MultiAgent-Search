"""工具参数模型：schema 由 pydantic 生成，和函数签名同源，避免手写 JSON 漂移。

注意：这里的字段就是模型能看到的"参数契约"。加 ge/le/enum 既给模型提示范围，
也方便将来在工具入口做 model_validate 校验。
"""
from typing import Literal

from pydantic import BaseModel, Field

from app.modules.knowledge.schemas import DocumentFilter


class SearchAgentArgs(BaseModel):
    query: str = Field(description="要搜索的问题")


class WeatherAgentArgs(BaseModel):
    query: str = Field(description="要查询的天气问题，例如：北京今天的天气、纽约明天的天气、上海未来三天天气")


class KbSearchArgs(DocumentFilter):
    """kb_search 的参数。"""

    query: str = Field(min_length=1, description="检索关键词或问题，原样保留专有名词、报错码和技术术语")
    top_k: int = Field(5, ge=1, le=20, description="返回片段数，默认 5")


class FetchUrlArgs(BaseModel):
    url: str = Field(min_length=1, max_length=2048, description="要读取的公开 HTTP 或 HTTPS 网页地址")


class TavilySearchArgs(BaseModel):
    """tavily_search 的参数。"""

    query: str = Field(description="搜索关键词")
    topic: Literal["general", "news"] = Field(
        "general",
        description="general=全网综合搜索；news=新闻索引（带时效性）。"
                    "用户问最近/最新/今天的资讯时用 news。",
    )
    days: int = Field(7, ge=1, le=30, description="topic=news 时生效：只返回最近 N 天的新闻，默认 7")


class WeatherArgs(BaseModel):
    """get_weather 的参数。"""

    city: str = Field(
        description="城市名称。国内城市用中文（如 北京、上海）；国外城市用英文或当地语言名"
                    "（如 New York、Tokyo、London），避免简体中文名查不到"
    )
    date: str = Field(
        default="today",
        description="起始日期：today（今天，默认）/ tomorrow（明天）/ yesterday（昨天）"
                    "或 YYYY-MM-DD",
    )
    days: int = Field(
        default=1,
        ge=1,
        le=16,
        description="从起始日期起连续查询的天数，默认 1；问「未来三天」时传 3（最多 16 天）",
    )
