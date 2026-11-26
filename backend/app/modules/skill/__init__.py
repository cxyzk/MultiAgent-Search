"""技能模块：扫描 builtin/ 下的 SKILL.md，把元信息登记成清单，
模型按需通过 load_skill 工具拉取正文。

内置技能跟着模块走（builtin/），要挂外部技能目录就设 SKILL_DIR。
"""
