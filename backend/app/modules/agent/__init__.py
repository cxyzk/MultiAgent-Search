"""主智能体和子智能体共用 LangGraph 执行器，自带 prompt 和 tools。

子智能体通过 system_prompt、tools 和 tool_map 配置，每次调用使用独立的图状态。
依赖方向：agent → knowledge / skill，不许反向。
"""
