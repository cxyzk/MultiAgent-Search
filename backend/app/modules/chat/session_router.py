from fastapi import APIRouter
from pydantic import BaseModel

from .deps import SessionServiceDep, TaskServiceDep


router = APIRouter()

# 列出所有的会话
@router.get("/session")
async def list_sessions(svc: SessionServiceDep):
    return await svc.list_sessions()

# 列出指定会话的所有消息
@router.get("/session/{session_id}/messages")
async def list_messages(session_id: str, svc: SessionServiceDep):
    return await svc.list_messages(session_id)


#删除指定的会话
@router.delete("/session/{session_id}")
async def delete_session(session_id: str, svc: SessionServiceDep):
    await svc.delete_session(session_id)
    return {"ok": True}


class RenameBody(BaseModel):
    title: str
@router.patch("/session/{session_id}")
async def rename_session(session_id:str, body:RenameBody, svc: SessionServiceDep):
    '''重命名会话'''
    await svc.rename_session(session_id, body.title)
    return {"ok": True}

@router.get("/session/{session_id}/tasks")
async def list_tasks(session_id: str, svc: TaskServiceDep):
    return await svc.list_tasks(session_id)
