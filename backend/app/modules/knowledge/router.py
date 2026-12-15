"""知识库接口：文档上传 / 列表 / 详情 / 删除 + 检索调试。

路径都是相对本模块的：/kb 前缀由 app/api/__init__.py 的 include_router(prefix=...) 统一加，
这里不要再手写 /kb，否则改前缀要全文搜。
"""
from fastapi import APIRouter, UploadFile, File, Form, HTTPException

from app.core.schemas import OkResponse
from .deps import KBServiceDep
from .extract import extract_text
from .retrieval.factory import get_retriever
from .schemas import Sharing, DocumentDetail, DocumentItem, DocumentUploadResponse, SearchRequest, SearchResponse
import asyncio
import os

router = APIRouter()

MAX_FILE_BYTES = 5 * 1024 * 1024   # 5MB 护栏：先让"太大"变成清晰失败


@router.post("/documents", response_model=DocumentUploadResponse)
async def upload_document(
    svc: KBServiceDep,
    file: UploadFile = File(None),
    content: str | None = Form(None),
    title: str | None = Form(None)
):
    """上传 md / txt / pdf / html 文件，或提交粘贴文本（二者给一个）"""
    if file is not None:
        raw = await file.read()
        if len(raw) > MAX_FILE_BYTES:
            raise HTTPException(413, "文件超过 5MB")
        name = file.filename or "未命名.txt"
        try:
            # pypdf 是同步库，丢到线程池里跑，避免阻塞事件循环
            text = await asyncio.to_thread(extract_text, name, raw)
        except ValueError as e:
            raise HTTPException(400, str(e))
        except Exception as e:
            raise HTTPException(400, f"文件解析失败：{type(e).__name__}: {e}")
        doc_title = title or os.path.splitext(os.path.basename(name))[0]
        source = name
    elif content:
        text = content
        doc_title = title or "粘贴文本"
        source = None
    else:
        raise HTTPException(400, "file 和 content 至少给一个")

    #去掉首位空白
    if not text.strip():
        raise HTTPException(400, "内容为空")
    return await svc.add_document(doc_title, text, source=source)



@router.get("/documents", response_model=list[DocumentItem])
async def list_documents(svc: KBServiceDep):
    '''获取文档列表'''
    return await svc.list_documents()

@router.get("/documents/{doc_id}", response_model=DocumentDetail)
async def get_document(doc_id: str, svc: KBServiceDep):
    '''获取文档详情'''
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
    '''
    删除文档
    '''
    await svc.delete_document(doc_id)
    return {"ok": True}



@router.post("/search", response_model=SearchResponse)
async def search_documents(req: SearchRequest):
     """检索调试：不经过 agent，直接看命中排序"""
     hits = await get_retriever().search(req.query, req.top_k)
     return {"query": req.query, "hits": hits}


