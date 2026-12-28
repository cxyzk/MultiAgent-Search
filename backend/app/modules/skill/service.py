"""提供当前已加载的技能清单。"""
from app.core.config import settings
from .repositories.loader import skill_registry


def capabilities() -> dict:
    return {
        "skills": {
            "enabled": settings.skill_enabled,
            "dir": str(skill_registry.dir),
            "items": [s.to_dict() for s in skill_registry.all()],
        }
    }


def initialize() -> None:
    skill_registry.load()


def get_skill(name: str):
    return skill_registry.get(name)


def list_skills():
    return skill_registry.all()


def catalog_text() -> str:
    return skill_registry.catalog_text()
