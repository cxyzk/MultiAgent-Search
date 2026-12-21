"""知识库 HTTP 接口，/kb 前缀和管理员权限由 app/router.py 统一配置。"""
from fastapi import APIRouter, File, Form, HTTPException, UploadFile

from app.core.schemas import OkResponse
from .deps import KBServiceDep
from .schemas import (
    DocumentDetail, DocumentItem, DocumentUploadResponse, SearchRequest, SearchResponse, Sharing,
)
from .service import InvalidDocument

router = APIRouter()
MAX_FILE_BYTES = 5 * 1024 * 1024


@router.post("/documents", response_model=DocumentUploadResponse)
async def upload_document(
    svc: KBServiceDep,
    file: UploadFile = File(None),
    content: str | None = Form(None),
    title: str | None = Form(None),
):
    """上传 md / txt / pdf / html 文件，或提交粘贴文本（二者给一个）"""
    try:
        if file is not None:
            raw = await file.read(MAX_FILE_BYTES + 1)
            if len(raw) > MAX_FILE_BYTES:
                raise HTTPException(413, "文件超过 5MB")
            return await svc.add_file(file.filename or "未命名.txt", raw, title)
        if content:
            return await svc.add_document(title or "粘贴文本", content)
        raise HTTPException(400, "file 和 content 至少给一个")
    except InvalidDocument as exc:
        raise HTTPException(400, str(exc)) from exc


@router.get("/documents", response_model=list[DocumentItem])
async def list_documents(svc: KBServiceDep):
    """获取文档列表"""
    return await svc.list_documents()


@router.get("/documents/{doc_id}", response_model=DocumentDetail)
async def get_document(doc_id: str, svc: KBServiceDep):
    """获取文档详情"""
    doc = await svc.get_document(doc_id)
    if doc is None:
        raise HTTPException(404, "文档不存在")
    return doc


@router.patch("/documents/{doc_id}/sharing", response_model=OkResponse)
async def share_document(doc_id: str, body: Sharing, svc: KBServiceDep):
    if not await svc.share(doc_id, body.is_shared):
        raise HTTPException(404, "文档不存在")
    return {"ok": True}


@router.delete("/documents/{doc_id}", response_model=OkResponse)
async def delete_document(doc_id: str, svc: KBServiceDep):
    """删除文档"""
    await svc.delete_document(doc_id)
    return {"ok": True}


@router.post("/search", response_model=SearchResponse)
async def search_documents(req: SearchRequest, svc: KBServiceDep):
    """检索调试：不经过 agent，直接看命中排序"""
    return await svc.search(req.query, req.top_k)
