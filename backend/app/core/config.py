import os
from pathlib import Path
from typing import Literal

from pydantic import PositiveFloat, PositiveInt, SecretStr, Field
from pydantic_settings import BaseSettings, SettingsConfigDict
from functools import lru_cache


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore")
    llm_base_url: str
    llm_api_key: str
    llm_model: str
    tavily_api_key: str = ""
    db_url: str
    jwt_secret: SecretStr = Field(min_length=32)

    agent_task_timeout: PositiveFloat = 600
    agent_model_timeout: PositiveFloat = 120
    agent_tool_timeout: PositiveFloat = 25
    agent_max_model_calls: PositiveInt = 16
    agent_max_tool_calls: PositiveInt = 24
    agent_model_concurrency: PositiveInt = 3
    agent_tool_concurrency: PositiveInt = 3
    agent_context_tokens: PositiveInt = 32000
    agent_history_tokens: PositiveInt = 8000
    agent_summary_tokens: PositiveInt = 1500
    agent_summary_timeout: PositiveFloat = 12
    agent_tool_reserve_tokens: PositiveInt = 12000
    agent_answer_reserve_tokens: PositiveInt = 4000

    kb_backend: Literal["postgres", "milvus"] = "postgres"
    milvus_uri: str = "http://127.0.0.1:19531"
    milvus_text_collection: str = "kb_text_v1"
    milvus_vector_collection: str = "kb_bge_m3_v1"
    embedding_dim: PositiveInt = 1024
    kb_data_dir: Path = Path(os.getenv("LOCALAPPDATA", Path.home() / ".local/share")) / "MultiAgent-Search" / "knowledge"

    embedding_base_url: str = ""
    embedding_api_key: str = ""
    embedding_model: str = ""
    retriever: str = "bm25"

    # Rerank：两阶段检索的第二段（先多召回，再精排）
    rerank_api_key: str = ""
    rerank_base_url: str = ""
    rerank_enabled: bool = False
    rerank_model: str = "BAAI/bge-reranker-v2-m3"

    # 查询改写：口语化问题 → 1~3 条检索式（需要一次 LLM 调用）
    query_rewrite_enabled: bool = False

    # 外部能力开关：Skill 技能包（关掉后 tools 列表里不会出现 load_skill）
    skill_enabled: bool = True
    skill_dir: str = ""          # 空 = app/modules/skill/builtin（内置技能）

    @property
    def enable_web_search(self) -> bool:
        return bool(self.tavily_api_key)


@lru_cache
def get_settings():
    return Settings()


settings = get_settings()
