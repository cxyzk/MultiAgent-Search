"""Agent 工具：回查历史来源和其他会话的研究。"""
from app.core.tool_schema import tool_schema
from ..schemas import RecallArgs, ResearchArgs
from ..services.evidence import recall_evidence as _recall_evidence
from ..services.research import recall_research as _recall_research


RECALL_EVIDENCE_SCHEMA = tool_schema(
    "recall_evidence", "从当前会话已保存的搜索和网页结果查证历史来源。无需联网。", RecallArgs,
)

RECALL_RESEARCH_SCHEMA = tool_schema(
    "recall_research", "查找本人其他会话的历史研究、结论及原始引用。", ResearchArgs,
)


async def recall_evidence(source_number: int | None = None, query: str = "", top_k: int = 3) -> dict:
    return await _recall_evidence(source_number=source_number, query=query, top_k=top_k)


async def recall_research(query: str = "", task_id: str = "", top_k: int = 3) -> dict:
    return await _recall_research(query=query, task_id=task_id, top_k=top_k)
