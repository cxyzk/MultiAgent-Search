"""能力发现接口：给前端/调试用，一眼看清当前装了哪些 Skill。"""

from fastapi import APIRouter

from app.core.config import settings
from .loader import skill_registry
from .schemas import CapabilitiesResponse

router = APIRouter()


@router.get("/capabilities", response_model=CapabilitiesResponse)
async def capabilities():
    """当前生效的外部能力。

    - skills：已加载的技能包（只给 name / description，正文要点开 load_skill 才有）
    """
    return {
        "skills": {
            "enabled": settings.skill_enabled,
            "dir": str(skill_registry.dir),
            "items": [s.to_dict() for s in skill_registry.all()],
        }
    }
