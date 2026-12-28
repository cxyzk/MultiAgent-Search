from fastapi import APIRouter, HTTPException

from .deps import MemoryServiceDep
from .services.personal import MemoryConflict, SummaryTooLong
from .schemas import Document, Entry, Key, Preference

router = APIRouter()


@router.get("")
async def memories(svc: MemoryServiceDep) -> list[Entry]:
    return await svc.memories()


@router.patch("")
async def edit(entry: Entry, svc: MemoryServiceDep) -> Entry:
    try:
        return await svc.edit(entry)
    except MemoryConflict as exc:
        raise HTTPException(409, str(exc)) from exc
    except SummaryTooLong as exc:
        raise HTTPException(422, str(exc)) from exc


@router.delete("", status_code=204)
async def forget(entry: Key, svc: MemoryServiceDep):
    try:
        await svc.forget(entry)
    except MemoryConflict as exc:
        raise HTTPException(409, str(exc)) from exc


@router.get("/settings")
async def settings(svc: MemoryServiceDep):
    return {"enabled": await svc.enabled()}


@router.put("/settings")
async def configure(preference: Preference, svc: MemoryServiceDep):
    await svc.configure(preference.enabled)
    return preference


@router.get("/summary")
async def summary(svc: MemoryServiceDep):
    return await svc.summary()


@router.put("/summary")
async def save_summary(body: Document, svc: MemoryServiceDep):
    try:
        return await svc.save_summary(body)
    except MemoryConflict as exc:
        raise HTTPException(409, str(exc)) from exc
    except SummaryTooLong as exc:
        raise HTTPException(422, str(exc)) from exc
