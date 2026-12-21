"""会话与后台任务。

router / session_router 接收 HTTP 请求，task_manager 调度进程内的任务。
service.TaskRunner 编排 Agent 并控制各阶段的短事务。
session_service 和 task_service 处理请求级操作，repositories 封装数据访问。
sse 维护进程内的会话订阅队列。
"""
