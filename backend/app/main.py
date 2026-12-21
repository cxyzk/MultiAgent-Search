import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from app.db.milvus import IndexUnavailable, milvus

from app.core.config import settings
from app.core.llm import close_llm_client
from app.core.schemas import HealthResponse
from app.db.session import SessionLocal, engine
from app.modules.chat.task_service import TaskService
from app.modules.knowledge.retrieval.rerank import close_client
from app.modules.skill.loader import skill_registry
from app.router import api_router


logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI):
    logging.basicConfig(format="%(asctime)s %(levelname)s %(name)s %(message)s")
    logging.getLogger("app").setLevel(logging.INFO)
    # 启动善后：上次进程退出时还在 running 的任务，标记为 interrupted
    async with SessionLocal() as db:
        await TaskService(db).interrupt_running()

    # Skill：扫一遍目录。坏文件只警告不阻断，加载结果可在 /api/capabilities 看到
    if settings.skill_enabled:
        skill_registry.load()
    else:
        logger.info("Skill 功能已关闭")

    if settings.kb_backend == "milvus":
        try:
            await milvus.start()
        except IndexUnavailable:
            logger.warning("Milvus 未就绪，知识库下次操作时重连")
    try:
        yield
    finally:
        await milvus.close()
        await close_client()
        await close_llm_client()
        await engine.dispose()


app = FastAPI(title="MultiAgent-Search", lifespan=lifespan)


@app.exception_handler(IndexUnavailable)
async def unavailable(request: Request, exc: IndexUnavailable):
    return JSONResponse(status_code=503, content={"detail": str(exc)})


@app.get("/health", response_model=HealthResponse)
async def health():
    return {"status": "ok"}


app.include_router(api_router, prefix="/api")
