"""提供当前已加载的技能清单。"""
from app.core.config import settings
from .loader import skill_registry


def capabilities() -> dict:
    return {
        "skills": {
            "enabled": settings.skill_enabled,
            "dir": str(skill_registry.dir),
            "items": [s.to_dict() for s in skill_registry.all()],
        }
    }
