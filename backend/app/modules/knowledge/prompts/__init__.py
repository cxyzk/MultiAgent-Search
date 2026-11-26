"""知识库模块的 prompt（查询改写）。

放在这里而不是 agent 的 prompts 目录：使用者是 retrieval/query_rewrite.py，
模块自己带自己的 prompt，就不需要反向依赖 agent。
"""
from pathlib import Path

from app.core.prompt import load

_DIR = Path(__file__).resolve().parent

QUERY_REWRITE_PROMPT = load(_DIR, "query_rewrite")

__all__ = ["QUERY_REWRITE_PROMPT"]
