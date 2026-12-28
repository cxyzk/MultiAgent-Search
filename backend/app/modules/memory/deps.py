from typing import Annotated

from fastapi import Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.context import current_user
from app.db.session import get_db
from .services.personal import PersonalMemoryService
from .repositories.personal import PersonalMemoryRepository


def get_memory_service(db: AsyncSession = Depends(get_db)) -> PersonalMemoryService:
    return PersonalMemoryService(PersonalMemoryRepository(db, current_user.get().id))


MemoryServiceDep = Annotated[PersonalMemoryService, Depends(get_memory_service)]
