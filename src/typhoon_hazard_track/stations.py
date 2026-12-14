"""在等面积投影下分区采样，生成模拟站点并以事务写入。"""

import json
import random
from decimal import Decimal
from pathlib import Path

from pyproj import CRS, Transformer
from shapely import Point, box, make_valid, union_all, transform as shapely_transform
from shapely.geometry import shape

from sqlalchemy import bindparam, text

from .coordinates import gcj02_coordinates_to_wgs84
from .database import database_engine


def transform(function, geometry):
    return shapely_transform(geometry, function, interleaved=False)


def generate_stations(path: Path, count: int, seed: int, input_crs: str, repair_geometries: bool = False) -> list[dict]:
    if count <= 0 or count > 999999:
        raise ValueError("站点数量必须在 1 至 999999 之间")
    document = json.loads(path.read_text(encoding="utf-8"))
    if document.get("type") != "FeatureCollection":
        raise ValueError("输入必须为 GeoJSON FeatureCollection")
    features = document.get("features", [])
    regions = []
    for feature in features:
        geometry = shape(feature["geometry"])
        if geometry.geom_type not in ("Polygon", "MultiPolygon"):
            raise ValueError("区域必须为 Polygon 或 MultiPolygon")
        if not geometry.is_valid and repair_geometries:
            geometry = make_valid(geometry)
            if geometry.geom_type == "GeometryCollection":
                geometry = union_all([g for g in geometry.geoms if g.geom_type in ("Polygon", "MultiPolygon")])
        if geometry.is_empty or not geometry.is_valid:
            raise ValueError(f"区域为空或几何无效 {feature.get('properties', {}).get('name')}，请核对边界或显式使用 --repair-geometries")
        regions.append(geometry)
    if not regions:
        raise ValueError("输入没有区域")
    if input_crs.upper() == "GCJ-02":
        to_wgs = gcj02_coordinates_to_wgs84
    else:
        source = CRS.from_user_input(input_crs)
        if not source.is_geographic:
            raise ValueError("输入坐标系必须是地理经纬度坐标系")
        to_wgs = Transformer.from_crs(source, 4326, always_xy=True).transform
    converted_regions = [transform(to_wgs, geometry) for geometry in regions]
    if any(not geometry.is_valid for geometry in converted_regions):
        raise ValueError("坐标转换后边界无效，请核对输入几何")
    boundary = union_all(converted_regions)
    xmin, ymin, xmax, ymax = boundary.bounds
    if not (-180 <= xmin < xmax <= 180 and -90 <= ymin < ymax <= 90):
        raise ValueError("经纬度范围异常")
    projection = CRS.from_proj4(
        f"+proj=laea +lat_0={(ymin+ymax)/2} +lon_0={(xmin+xmax)/2} +datum=WGS84 +units=m"
    )
    forward = Transformer.from_crs(4326, projection, always_xy=True).transform
    inverse = Transformer.from_crs(projection, 4326, always_xy=True).transform
    area = transform(forward, boundary)
    rng = random.Random(seed)
    points = []

    def sample(region, number):
        left, bottom, right, top = region.bounds
        if number == 1:
            for _ in range(100000):
                point = Point(rng.uniform(left, right), rng.uniform(bottom, top))
                if region.contains(point):
                    lon, lat = inverse(point.x, point.y)
                    lon = Decimal(str(lon)).quantize(Decimal("0.000001"))
                    lat = Decimal(str(lat)).quantize(Decimal("0.000001"))
                    if boundary.covers(Point(float(lon), float(lat))):
                        points.append((lon, lat))
                        return
            raise ValueError("狭小或离散区域采样失败，请检查边界")
        first = number // 2
        target = region.area * first / number
        horizontal = right - left >= top - bottom
        low, high = (left, right) if horizontal else (bottom, top)
        for _ in range(45):
            middle = (low + high) / 2
            mask = box(left, bottom, middle, top) if horizontal else box(left, bottom, right, middle)
            part = region.intersection(mask)
            if part.area < target:
                low = middle
            else:
                high = middle
        sample(part, first)
        sample(region.difference(part), number - first)

    sample(area, count)
    if len(set(points)) != count:
        raise ValueError("六位小数精度下存在重复坐标，请调整随机种子或数量")
    # 按每个输入面的覆盖关系填写区县名，不推断文件中不存在的行政区名称。
    wgs_regions = [(geometry, feature.get("properties") or {})
                   for geometry, feature in zip(converted_regions, features)]
    rows = []
    for index, (lon, lat) in enumerate(points, 1):
        point = Point(float(lon), float(lat))
        props = next((p for geometry, p in wgs_regions if geometry.covers(point)), {})
        rows.append(dict(station_code=f"SIM{index:06d}", station_name=f"模拟站点{index:06d}",
                         longitude=lon, latitude=lat,
                         county=props.get("name") if props.get("level") == "district" else None))
    return rows


def import_stations(rows: list[dict], password: str) -> tuple[int, int]:
    engine = database_engine(password)
    added = skipped = 0
    try:
        with engine.begin() as connection:
            connection.execute(text("SELECT pg_advisory_xact_lock(hashtext('station.import'))"))
            query = text("SELECT station_code, station_name, longitude, latitude, county, province FROM typhoon.station WHERE station_code IN :codes").bindparams(bindparam("codes", expanding=True))
            existing = {}
            for record in connection.execute(query, {"codes": [r["station_code"] for r in rows]}).mappings():
                code = record["station_code"]
                if code in existing:
                    raise ValueError(f"库内站点编号重复 {code}")
                existing[code] = dict(record)
            pending = []
            for row in rows:
                old = existing.get(row["station_code"])
                if old is None:
                    pending.append(row)
                elif old == row:
                    skipped += 1
                else:
                    raise ValueError(f"站点内容冲突 {row['station_code']}，整批回滚")
            if pending:
                connection.execute(text("INSERT INTO typhoon.station (station_code, station_name, longitude, latitude, county, province) VALUES (:station_code, :station_name, :longitude, :latitude, :county, :province)"), pending)
            added = len(pending)
    finally:
        engine.dispose()
    return added, skipped
