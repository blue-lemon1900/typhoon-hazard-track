"""按台风主键读取站点归一化危险性指数，导出广东省克里金插值 GeoTIFF。"""

import argparse
import os
import re

from numpy.linalg import LinAlgError
from pyproj.exceptions import ProjError
from rasterio.errors import RasterioError
from sqlalchemy.exc import SQLAlchemyError

from typhoon_hazard_track.kriging import (
    DEFAULT_RESOLUTION_M,
    OUTPUT_DIR,
    TYPHOON_ID_PATTERN,
    export_hazard_geotiff,
)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--typhoon-id", required=True, help="typhoon_list.id，例如 UUID 或雪花 ID")
    parser.add_argument("--resolution-m", type=int, default=DEFAULT_RESOLUTION_M,
                        help="像元边长（米），默认 %(default)s")
    args = parser.parse_args()
    if not re.fullmatch(TYPHOON_ID_PATTERN, args.typhoon_id):
        parser.error("台风 ID 须为 1 至 36 位字母、数字、下划线或连字符")
    if args.resolution_m <= 0:
        parser.error("分辨率须为正整数米")
    password = os.environ.get("DB_PASSWORD")
    if not password:
        parser.error("请先设置 DB_PASSWORD 环境变量")

    try:
        result = export_hazard_geotiff(args.typhoon_id, args.resolution_m, password, OUTPUT_DIR)
    except (ValueError, OSError, SQLAlchemyError, ProjError, RasterioError, LinAlgError) as exc:
        message = str(getattr(exc, "orig", exc)).replace(password, "***")
        raise SystemExit(f"导出失败，{message}") from None
    print(f"有效站点 {result.stations} 个，跳过空指数 {result.missing} 个。")
    print(f"已生成 {result.path}，{result.width} × {result.height} 像元，"
          f"有效 {result.valid} 个，限幅 {result.clipped} 个。")


if __name__ == "__main__":
    main()
