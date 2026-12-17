"""台风轨迹 HTTP 服务入口。"""

from typing import Literal

from fastapi import FastAPI
from pydantic import BaseModel

app = FastAPI(title="台风轨迹服务")


class HealthResponse(BaseModel):
    status: Literal["ok"]


@app.get("/health", summary="检查 HTTP 服务是否可用")
async def health() -> HealthResponse:
    """仅检查服务能否响应请求，不访问数据库。"""
    return HealthResponse(status="ok")
