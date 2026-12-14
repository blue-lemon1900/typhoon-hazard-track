"""从区域 GeoJSON 生成模拟站点，手动运行时写入数据库。"""

import argparse
import os
from pathlib import Path

from sqlalchemy.exc import SQLAlchemyError

from typhoon_hazard_track.stations import generate_stations, import_stations


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--geojson", type=Path, default=Path("data/geojson/广东省.geojson"))
    parser.add_argument("--province", default="广东省", help="写入的省级名称，默认广东省；其他区域请明确指定")
    parser.add_argument("--count", type=int, default=4000)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--input-crs", required=True, help="输入坐标系，支持 GCJ-02 或 EPSG:4326 等地理坐标系，输出统一为 WGS84")
    parser.add_argument("--repair-geometries", action="store_true", help="允许在内存中使用 make_valid 修复无效边界，不修改原文件")
    parser.add_argument("--dry-run", action="store_true", help="仅在内存验证生成结果，不写文件或数据库")
    args = parser.parse_args()
    password = os.environ.get("DB_PASSWORD", "")
    if not args.dry_run and not password:
        parser.error("请先设置 DB_PASSWORD 环境变量")
    try:
        rows = generate_stations(args.geojson, args.count, args.seed, args.input_crs, args.repair_geometries)
        for row in rows:
            row["province"] = args.province
        print(f"已在输入边界内生成 {len(rows)} 个模拟站点，随机种子 {args.seed}")
        if not args.dry_run:
            added, skipped = import_stations(rows, password)
            print(f"station 新增 {added} 条，跳过 {skipped} 条")
    except (ValueError, KeyError, TypeError, OSError, SQLAlchemyError) as exc:
        message = str(exc)
        if password:
            message = message.replace(password, "***")
        raise SystemExit(f"执行失败，数据库事务如已启动将回滚。{message}") from None


if __name__ == "__main__":
    main()
