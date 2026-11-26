"""prompt 的读取与渲染（通用工具，不含任何业务文本）。

各模块自带 .md，在自己的 prompts/__init__.py 里调用这里的 load()。
占位符用 $name（string.Template），不用 {name}（str.format）：
prompt 里迟早要放 JSON 示例，{ } 在 format 下必须写成 {{ }}，改一次错一次。
真要写一个美元符号，写 $$。
"""
from pathlib import Path
from string import Template


def load(directory: str | Path, name: str) -> str:
    """读 <directory>/<name>.md。

    文件缺失或编码错误会在 import 时暴露，属于我们想要的 fail fast——
    总比线上跑到一半才发现 prompt 没加载上强。
    """
    return (Path(directory) / f"{name}.md").read_text(encoding="utf-8")


def render(template: str, **values: str) -> str:
    """严格替换：占位符没给值就直接抛 KeyError，不做静默兜底。"""
    return Template(template).substitute(**values)
