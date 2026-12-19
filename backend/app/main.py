from fastapi import  FastAPI
from app.router import api_router
from contextlib import asynccontextmanager
import logging
from app.core.config import settings
from app.core.schemas import HealthResponse
from app.db.session import SessionLocal, engine
from sqlalchemy import func, update
from app.db.models import Task
from app.modules.knowledge.retrieval.rerank import close_client
from app.core.llm import close_llm_client
from app.modules.skill.loader import skill_registry

logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI):
    logging.basicConfig(format="%(asctime)s %(levelname)s %(name)s %(message)s")
    logging.getLogger("app").setLevel(logging.INFO)
    # 启动善后：上次进程退出时还在 running 的任务，标记为 interrupted
    async with SessionLocal() as db:
        await db.execute(
            update(Task).where(Task.status == "running").values(status="interrupted", finished_at=func.now())
        )
        await db.commit()

    # Skill：扫一遍目录。坏文件只警告不阻断，加载结果可在 /api/capabilities 看到
    if settings.skill_enabled:
        skill_registry.load()
    else:
        logger.info("Skill 功能已关闭")

    yield
    # 进程退出：优雅关闭共享连接池，避免对端等超时 + ResourceWarning
    await close_client()
    await close_llm_client()
    await engine.dispose()

app=FastAPI(title="MultiAgent-Search",lifespan=lifespan)

@app.get("/health", response_model=HealthResponse)
async def health():
    return {"status": "ok"}
app.include_router(api_router,prefix="/api")




