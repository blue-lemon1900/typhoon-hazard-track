"""根据实测点线性连线检测进入区域的候选事件。"""

import json
from datetime import timedelta
from pathlib import Path

from shapely import LineString, Point, make_valid, transform, union_all
from shapely.geometry import shape

from .coordinates import gcj02_coordinates_to_wgs84


def load_boundary(path: Path, repair: bool = False):
    """读取已确认使用 GCJ-02 的区域，在内存转为 WGS84。"""
    document = json.loads(path.read_text(encoding="utf-8"))
    if document.get("type") != "FeatureCollection":
        raise ValueError("输入必须是 FeatureCollection")
    regions = []
    for feature in document.get("features", []):
        geometry = shape(feature["geometry"])
        if geometry.geom_type not in ("Polygon", "MultiPolygon"):
            raise ValueError("区域必须是 Polygon 或 MultiPolygon")
        if not geometry.is_valid and repair:
            geometry = make_valid(geometry)
            if geometry.geom_type == "GeometryCollection":
                geometry = union_all([g for g in geometry.geoms if g.geom_type in ("Polygon", "MultiPolygon")])
        if geometry.is_empty or not geometry.is_valid:
            raise ValueError("边界为空或无效，请核对文件或指定 --repair-geometries")
        geometry = transform(geometry, gcj02_coordinates_to_wgs84, interleaved=False)
        if not geometry.is_valid:
            raise ValueError("转换后的边界无效")
        regions.append(geometry)
    if not regions:
        raise ValueError("边界文件中没有面")
    return union_all(regions)


def segment_entries(boundary, start, end):
    """切分边界交点之间的开区间，只将外部到内部的转变计为进入。"""
    if start == end:
        return []
    # 将来源中超过 180 度的经度归一化只用于计算，不修改数据库。
    if abs(end[0] - start[0]) > 180:
        # 按较短路径展开，避免日期变更线另一侧的轨迹横穿广东。
        end = (end[0] + (360 if end[0] < start[0] else -360), end[1])
    line = LineString([start, end])
    intersection = line.intersection(boundary.boundary)
    positions = {0.0, 1.0}

    def collect(geometry):
        if geometry.is_empty:
            return
        if hasattr(geometry, "geoms"):
            for child in geometry.geoms:
                collect(child)
        elif geometry.geom_type == "Point":
            positions.add(line.project(geometry, normalized=True))
        else:
            for coordinate in geometry.coords:
                positions.add(line.project(Point(coordinate), normalized=True))

    collect(intersection)
    cuts = sorted(positions)
    previous_inside = boundary.contains(Point(start))
    entries = []
    for left, right in zip(cuts, cuts[1:]):
        inside = boundary.contains(line.interpolate((left + right) / 2, normalized=True))
        if inside and not previous_inside:
            point = line.interpolate(left, normalized=True)
            entries.append((left, point.x, point.y))
        previous_inside = inside
    return entries


def detect_entries(boundary, observations):
    """返回候选事件及首点是否已在区域内。时间重复或倒序时拒绝估算。"""
    events = []
    if not observations:
        return events, False
    def coordinate(row):
        return ((float(row["longitude"]) + 180) % 360 - 180, float(row["latitude"]))
    first_inside = boundary.contains(Point(coordinate(observations[0])))
    for previous, current in zip(observations, observations[1:]):
        duration = current["observed_at"] - previous["observed_at"]
        if duration <= timedelta(0):
            raise ValueError("同一台风实测时间重复或倒序，无法确定连线顺序")
        segment_events = segment_entries(boundary, coordinate(previous), coordinate(current))
        for crossing_index, (fraction, longitude, latitude) in enumerate(segment_events, 1):
            events.append({
                "segment_entry": crossing_index,
                "entered_at": previous["observed_at"] + duration * fraction,
                "longitude": longitude, "latitude": latitude,
                "start_at": previous["observed_at"], "end_at": current["observed_at"],
                "start_id": previous["id"], "end_id": current["id"],
                "intensity": nearest_value(previous.get("intensity"), current.get("intensity"), fraction),
                "pressure_hpa": interpolated_value(previous.get("pressure_hpa"), current.get("pressure_hpa"), fraction),
                "wind_speed_ms": interpolated_value(previous.get("wind_speed_ms"), current.get("wind_speed_ms"), fraction),
            })
    return events, first_inside


def nearest_value(before, after, fraction):
    """等级代码不可数值插值，取时间上最近且非空的实测值，平局取进入前。"""
    values = (before, after) if fraction <= 0.5 else (after, before)
    return next((value for value in values if value is not None), None)


def interpolated_value(before, after, fraction):
    """数值字段按时间比例线性插值，单侧缺失时采用另一侧实测值。"""
    from decimal import Decimal

    if before is None:
        return Decimal(str(after)) if after is not None else None
    if after is None:
        return Decimal(str(before))
    start, end = Decimal(str(before)), Decimal(str(after))
    ratio = Decimal(str(fraction))
    return start + (end - start) * ratio
