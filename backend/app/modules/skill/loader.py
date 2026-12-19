"""Skill 加载器：把 builtin/ 下的 Markdown 变成可被模型按需加载的能力包。

一个 skill 就是一个目录 + 一个 SKILL.md：

    app/modules/skill/builtin/weekly-report/SKILL.md
    ---
    name: weekly-report
    description: 一句话说明「什么时候该用」（模型只看这句决定要不要加载）
    ---
    正文：详细步骤 / 模板 / 约束（只有真的用到时才会进上下文）

这是 Anthropic 提的 progressive disclosure（渐进式披露）：
清单进 system prompt（几十 token），正文按需读取（几百上千 token）。
好处是加 skill 不涨常驻 prompt，加十个也只有十行摘要。
"""
from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from pathlib import Path

import yaml

from app.core.config import settings

logger = logging.getLogger(__name__)

# 内置技能跟着模块走：__file__ = .../skill/loader.py → 同目录下的 builtin/
# 不用 parents[N] 往上找——搬动 app 目录时那个层级很容易算错（踩过一次，5 个测试全挂）
DEFAULT_SKILL_DIR = Path(__file__).resolve().parent / "builtin"

_FRONTMATTER = re.compile(r"^---\s*\n(.*?)\n---\s*\n?(.*)$", re.S)
MAX_SKILL_CHARS = 8000        # 单个 skill 正文上限，防止把上下文撑爆


@dataclass
class Skill:
    name: str
    description: str
    body: str
    path: Path

    def to_dict(self) -> dict:
        return {"name": self.name, "description": self.description, "path": str(self.path)}


def _parse(path: Path) -> Skill | None:
    """解析单个 SKILL.md；格式不对就跳过并记日志，不让一个坏文件拖垮全局。"""
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as e:
        logger.warning("Skill 读取失败 %s：%s", path, e)
        return None

    match = _FRONTMATTER.match(text)
    if not match:
        logger.warning("Skill %s 缺少 frontmatter（--- 包裹的元信息），已跳过", path)
        return None

    try:
        meta = yaml.safe_load(match.group(1)) or {}
    except yaml.YAMLError as e:
        logger.warning("Skill %s frontmatter 解析失败：%s", path, e)
        return None
    if not isinstance(meta, dict):
        return None

    # name 缺省用目录名：目录名就是稳定的标识符
    name = str(meta.get("name") or path.parent.name).strip()
    description = str(meta.get("description") or "").strip()
    if not description:
        logger.warning("Skill %s 缺 description（模型无法判断何时加载），已跳过", path)
        return None

    body = match.group(2).strip()
    if len(body) > MAX_SKILL_CHARS:
        body = body[:MAX_SKILL_CHARS] + "\n\n…（内容过长已截断）"
    return Skill(name=name, description=description, body=body, path=path)


class SkillRegistry:
    def __init__(self, skill_dir: Path | None = None) -> None:
        self._dir = skill_dir
        self._skills: dict[str, Skill] | None = None      # None = 还没扫过

    @property
    def dir(self) -> Path:
        # 允许用 SKILL_DIR 指向别处（比如部署时挂在只读目录）
        if self._dir:
            return self._dir
        custom = (settings.skill_dir or "").strip()
        return Path(custom).expanduser().resolve() if custom else DEFAULT_SKILL_DIR

    def load(self, force: bool = False) -> dict[str, Skill]:
        if self._skills is not None and not force:
            return self._skills

        skills: dict[str, Skill] = {}
        root = self.dir
        if not root.exists():
            self._skills = skills
            return skills

        for path in sorted(root.glob("*/SKILL.md")):
            skill = _parse(path)
            if not skill:
                continue
            if skill.name in skills:
                logger.warning("Skill 重名：%s（%s 覆盖 %s）",
                               skill.name, path, skills[skill.name].path)
            skills[skill.name] = skill

        self._skills = skills
        logger.info("已加载 %d 个 skill：%s", len(skills), ", ".join(skills) or "-")
        return skills

    def get(self, name: str) -> Skill | None:
        return self.load().get(name)

    def all(self) -> list[Skill]:
        return list(self.load().values())

    def catalog_text(self) -> str:
        """给 system prompt 用的清单：只有 name + description。"""
        skills = sorted(self.all(), key=lambda s: s.name)
        if not skills:
            return ""
        return "\n".join(f"- {s.name}：{s.description}" for s in skills)


skill_registry = SkillRegistry()
