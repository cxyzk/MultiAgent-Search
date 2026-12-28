"""Skill 能力的装配测试。

只测「纯逻辑」这段：目录扫描、frontmatter 解析、主 agent 是否真把工具挂上去。
不依赖外部服务，也不会调 LLM。
"""
from app.modules.skill.tools import load_skill as skill_tool
from app.modules.skill.repositories.loader import SkillRegistry, skill_registry


def test_bundled_skills_loaded():
    skills = skill_registry.load()
    assert "deep-research" in skills
    assert "weekly-report" in skills
    # description 是模型判断"要不要加载"的唯一依据，不能为空
    assert all(s.description for s in skills.values())


def test_catalog_only_has_name_and_description():
    text = skill_registry.catalog_text()
    assert "- deep-research：" in text
    assert "执行步骤" not in text          # 正文绝不能进常驻 prompt


async def test_load_skill_returns_body():
    result = await skill_tool.load_skill("deep-research")
    assert result["name"] == "deep-research"
    assert "执行步骤" in result["instructions"]


async def test_load_skill_unknown_returns_candidates():
    result = await skill_tool.load_skill("not-exist")
    assert "error" in result
    assert "deep-research" in result["available"]


def test_missing_dir_is_empty(tmp_path):
    registry = SkillRegistry(tmp_path / "nope")
    assert registry.all() == []
    assert registry.catalog_text() == ""


def test_bad_skill_file_skipped(tmp_path):
    """格式不对只跳过自己，不能让整个目录加载失败。"""
    broken = tmp_path / "broken"
    broken.mkdir()
    (broken / "SKILL.md").write_text("没有 frontmatter 的正文", encoding="utf-8")

    no_desc = tmp_path / "no-desc"
    no_desc.mkdir()
    (no_desc / "SKILL.md").write_text("---\nname: no-desc\n---\n正文", encoding="utf-8")

    assert SkillRegistry(tmp_path).all() == []


async def test_main_agent_registers_load_skill(monkeypatch):
    import app.modules.agent.main as ma

    captured: dict = {}

    async def fake_graph(**kwargs):
        captured.update(kwargs)
        return "ok"

    monkeypatch.setattr(ma, "run_agent_graph", fake_graph)
    await ma.run_main_agent("帮我写个周报", kb_titles=[])

    names = [t["function"]["name"] for t in captured["tools"]]
    assert "load_skill" in names
    assert "load_skill" in captured["tool_map"]
    assert "weekly-report" in captured["system_prompt"]
