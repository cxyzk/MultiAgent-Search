"""agent 模块：循环引擎 + 主智能体 + 子智能体，自带 prompt 和 tools。

子智能体 ≈ (system_prompt, tools, tool_map) 三元组，共用 loop.py 里的同一个循环引擎。
依赖方向：agent → knowledge / skill，不许反向。
"""
