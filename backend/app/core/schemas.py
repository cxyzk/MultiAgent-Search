from typing import Literal

from pydantic import BaseModel


class OkResponse(BaseModel):
    ok: bool


class HealthResponse(BaseModel):
    status: Literal["ok"]
