"""台风轨迹 HTTP 服务入口。"""

import os
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Lock
from typing import Annotated, Literal

from fastapi import Depends, FastAPI, HTTPException, Path as PathParam, Query
from fastapi.responses import FileResponse
from numpy.linalg import LinAlgError
from pydantic import BaseModel
from pyproj.exceptions import ProjError
from rasterio.errors import RasterioError
from sqlalchemy.exc import SQLAlchemyError

from .kriging import (
    DEFAULT_RESOLUTION_M,
    OUTPUT_DIR,
    TYPHOON_ID_PATTERN,
    NoImpactData,
    export_hazard_geotiff,
)

app = FastAPI(title="台风轨迹服务")
_export_lock = Lock()


class HealthResponse(BaseModel):
    status: Literal["ok"]


@app.get("/health", summary="检查 HTTP 服务是否可用")
async def health() -> HealthResponse:
    """仅检查服务能否响应请求，不访问数据库。"""
    return HealthResponse(status="ok")


def download_directory():
    """请求结束后清理下载副本，包括传输中断的情况。"""
    try:
        OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
        with TemporaryDirectory(dir=OUTPUT_DIR) as directory:
            yield Path(directory)
    except OSError as exc:
        raise HTTPException(500, "无法读写 GeoTIFF 文件") from exc


@app.post(
    "/api/typhoons/{typhoon_id}/hazard-geotiff",
    summary="生成并下载广东省归一化危险性指数 GeoTIFF",
    response_class=FileResponse,
    responses={
        200: {"content": {"image/tiff": {"schema": {"type": "string", "format": "binary"}}}},
        404: {"description": "没有该台风的站点影响记录"},
        422: {"description": "参数无效或站点数据不足以插值"},
        500: {"description": "GeoTIFF 生成或保存失败"},
        503: {"description": "数据库未配置或不可用"},
    },
)
def download_hazard_geotiff(
    typhoon_id: Annotated[str, PathParam(pattern=TYPHOON_ID_PATTERN, description="typhoon_list.id")],
    directory: Annotated[Path, Depends(download_directory)],
    resolution_m: Annotated[int, Query(gt=0, description="像元边长（米）")] = DEFAULT_RESOLUTION_M,
):
    """每次读取最新站点数据，保存到 data/processed/ 并返回同一份文件。"""
    password = os.environ.get("DB_PASSWORD")
    if not password:
        raise HTTPException(503, "服务端未配置数据库密码")
    try:
        # 每个进程一次计算一场，避免同时分配多份站点距离矩阵。
        with _export_lock:
            result = export_hazard_geotiff(typhoon_id, resolution_m, password, directory)
            # 保留本次请求的文件，随后同名导出只替换公共路径。
            published = directory / "published.tif"
            published.hardlink_to(result.path)
            published.replace(OUTPUT_DIR / result.path.name)
    except NoImpactData as exc:
        raise HTTPException(404, str(exc)) from exc
    except SQLAlchemyError as exc:
        raise HTTPException(503, "站点数据查询失败") from exc
    except (OSError, RasterioError, ProjError, LinAlgError) as exc:
        raise HTTPException(500, "GeoTIFF 生成失败") from exc
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    return FileResponse(result.path, media_type="image/tiff", filename=result.path.name)
