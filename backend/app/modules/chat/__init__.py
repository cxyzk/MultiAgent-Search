"""对话模块：任务提交、流式推送、会话与消息的读写。

一次对话涉及的三个东西都在这里：
- router / session_router  HTTP 层（/task、/events、/session）
- task_service            后台编排（TaskRunner 跑 agent 循环）
- sse                    进程级单例，维护 (session_id, client_id) → 队列
"""
