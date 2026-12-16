"""按台风全程向量化计算站点距离、风圈、简化 Holland 风场及试算指数。"""

from dataclasses import dataclass
from datetime import datetime, timedelta
from math import ceil

import numpy as np

from .region_entries import interpolated_value, nearest_value
from .tracks import WIND_LEVELS

EARTH_KM = 6371.0088
LEVELS = (7, 10, 12)
THRESHOLDS = np.array([30, 50, 64]) * (1.852 / 3.6)
B = 1.5
ENV_HPA = 1010.0
DEFAULT_RMW_KM = 30.0
MAX_GAP = timedelta(hours=6)
STEP_SECONDS = 300
VERSION = "holland-trial-v2"


@dataclass
class Fix:
    source: dict
    time: datetime
    center: np.ndarray
    wind: float
    pressure: float
    radii: np.ndarray
    rmw: np.ndarray


def unit_vectors(lon, lat):
    """球面单位向量，兼容来源中超过 180° 的经度。"""
    lon, lat = np.radians(lon), np.radians(lat)
    return np.stack((np.cos(lat) * np.cos(lon), np.cos(lat) * np.sin(lon),
                     np.sin(lat)), axis=-1)


def infer_rmw(wind, radii):
    """按象限用风圈外侧解反推最大风速半径，多个有效阈值取中位数。"""
    result = np.full(4, DEFAULT_RMW_KM)
    if not np.isfinite(wind) or wind <= 0:
        return result
    candidates = [[] for _ in range(4)]
    for speed, ring in zip(THRESHOLDS, radii):
        if speed > wind:
            continue
        # x=(Rmax/r)^B，在外侧 0 < x <= 1，x exp(1-x) 单调递增。
        target = (speed / wind) ** 2
        lo, hi = 0.0, 1.0
        for _ in range(40):
            mid = (lo + hi) / 2
            if mid * np.exp(1 - mid) < target:
                lo = mid
            else:
                hi = mid
        for q, radius in enumerate(ring):
            if radius > 0:
                candidates[q].append(radius * hi ** (1 / B))
    for q, values in enumerate(candidates):
        if values:
            result[q] = np.median(values)
    return result


def make_fix(row):
    wind = float(row["wind_speed_ms"]) if row["wind_speed_ms"] is not None else np.nan
    pressure = float(row["pressure_hpa"]) if row["pressure_hpa"] is not None else np.nan
    radii = np.full((3, 4), np.nan)
    radii[wind < THRESHOLDS] = 0
    for code, values in row["rings"].items():
        level = WIND_LEVELS.get(code)
        if level in LEVELS:
            radii[LEVELS.index(level)] = values
    return Fix(row, row["observed_at"],
               unit_vectors(float(row["longitude"]), float(row["latitude"])),
               wind, pressure, radii, infer_rmw(wind, radii))


def holland(distance, rmw, wind, pressure):
    """归一化 Holland 径向风速与气压。中心取风速零和实测中心气压。"""
    x = (rmw / np.maximum(distance, 1e-9)) ** B
    velocity = wind * np.sqrt(x * np.exp(1 - x))
    local_pressure = pressure + (ENV_HPA - pressure) * np.exp(-x)
    return velocity, local_pressure


def hazard(peak, hours):
    if not np.isfinite(peak) or hours is None:
        return None, None
    score = round(float(70 * min(peak / 50, 1) + 30 * min(hours / 24, 1)), 4)
    return score, min(5, int(score // 20) + 1)


def normalize_hazard_indices(rows: list[dict]) -> None:
    """使用同一场台风全部站点的有效指数做 Min-Max 归一化。"""
    scores = [row["hazard_index"] for row in rows if row["hazard_index"] is not None]
    minimum = min(scores, default=0)
    span = max(scores, default=0) - minimum
    for row in rows:
        score = row["hazard_index"]
        if score is None:
            normalized = None
        elif span == 0:
            normalized = 0.0
        else:
            normalized = round((score - minimum) / span, 6)
        row["hazard_index_normalized"] = normalized


def closest_fields(fixes, index, fraction, center, distance):
    a = fixes[index]
    b = fixes[index + 1] if fraction else a
    lon = np.degrees(np.arctan2(center[1], center[0]))
    lat = np.degrees(np.arcsin(np.clip(center[2], -1, 1)))

    def value(field):
        if fraction == 1:
            return b.source[field]
        return interpolated_value(a.source[field], b.source[field], fraction)

    return dict(
        min_distance_km=round(float(distance), 3),
        closest_at=a.time + (b.time - a.time) * fraction,
        closest_longitude=round(float(lon), 6),
        closest_latitude=round(float(lat), 6),
        closest_intensity=nearest_value(a.source["intensity"], b.source["intensity"], fraction),
        closest_pressure_hpa=value("pressure_hpa"),
        closest_wind_speed_ms=value("wind_speed_ms"),
        closest_move_speed_kmh=value("move_speed_kmh"),
    )


def timeline(fixes, sites, nearest):
    """沿较短大圆弧取样，同时解析求解站点到各段的最近点。断档只比较端点。"""
    best, indices, fractions, centers = nearest
    for i, a in enumerate(fixes):
        b = fixes[i + 1] if i + 1 < len(fixes) else None
        connected = b is not None and b.time - a.time <= MAX_GAP
        theta = 0.0
        tangent = np.zeros(3)
        if connected:
            cross = np.cross(a.center, b.center)
            theta = np.arctan2(np.linalg.norm(cross), a.center @ b.center)
            if theta > 1e-12:
                tangent = np.cross(cross / np.linalg.norm(cross), a.center)
        if theta > 1e-12:
            along = np.arctan2(sites @ tangent, sites @ a.center)
            # 超出弧段的投影由两个实测端点竞争，避免日期变更线绕行。
            along = np.where((along > 0) & (along < theta), along, 0.0)
            projected = (np.cos(along[:, None]) * a.center
                         + np.sin(along[:, None]) * tangent)
            frac = along / theta
        else:
            projected = np.broadcast_to(a.center, sites.shape)
            frac = np.zeros(len(sites))
        chord = np.linalg.norm(sites - projected, axis=1)
        closer = chord < best
        best[closer] = chord[closer]
        indices[closer] = i
        fractions[closer] = frac[closer]
        centers[closer] = projected[closer]

        yield a
        if not connected:
            continue
        duration = b.time - a.time
        steps = ceil(duration.total_seconds() / STEP_SECONDS)
        for step in range(1, steps):
            f = step / steps
            center = a.center * np.cos(theta * f) + tangent * np.sin(theta * f)
            yield Fix(a.source, a.time + duration * f, center,
                      (1 - f) * a.wind + f * b.wind,
                      (1 - f) * a.pressure + f * b.pressure,
                      (1 - f) * a.radii + f * b.radii,
                      (1 - f) * a.rmw + f * b.rmw)


def fields_at(fix, sites):
    x, y, _ = fix.center
    east = np.array([-y, x, 0.0])
    north = np.cross(fix.center, east)
    # NE, SE, SW, NW。坐标轴上的点归到东侧或北侧。
    west = sites @ east < -1e-14
    south = sites @ north < -1e-14
    quadrant = np.where(west, np.where(south, 2, 3), np.where(south, 1, 0))
    chord = np.linalg.norm(sites - fix.center, axis=1)
    distance = 2 * EARTH_KM * np.arcsin(np.minimum(chord / 2, 1))
    radius = fix.radii[:, quadrant]
    covered = (radius > 0) & (distance <= radius)
    wind, pressure = holland(distance, fix.rmw[quadrant], fix.wind, fix.pressure)
    return covered, wind, pressure


def compute_impacts(typhoon_id, stations, observations):
    """输入按时刻升序的同一台风实测点，返回全部站点结果和资料质量提示。"""
    if not stations:
        raise ValueError("站点表为空")
    fixes = [make_fix(row) for row in observations]
    if not fixes:
        raise ValueError(f"台风 {typhoon_id} 没有实测点，无法统计")
    gaps = [b.time - a.time for a, b in zip(fixes, fixes[1:])]
    if any(gap <= timedelta(0) for gap in gaps):
        raise ValueError(f"台风 {typhoon_id} 实测时间重复或倒序")
    broken = sum(gap > MAX_GAP for gap in gaps)
    incomplete = np.isnan(np.stack([fix.radii for fix in fixes])).any(axis=(0, 2))
    if broken or len(fixes) == 1:
        incomplete[:] = True

    sites = unit_vectors([float(s["longitude"]) for s in stations],
                         [float(s["latitude"]) for s in stations])
    n = len(sites)
    nearest = (np.full(n, np.inf), np.zeros(n, dtype=int), np.zeros(n), np.empty((n, 3)))
    first = np.full((3, n), np.nan)
    last = np.full((3, n), np.nan)
    seconds = np.zeros((3, n))
    seen = np.zeros((3, n), dtype=bool)
    peak, low = np.full(n, -np.inf), np.full(n, np.inf)
    peak_at, low_at = np.zeros(n), np.zeros(n)
    strong_seconds = np.zeros(n)
    valid_seconds = 0.0
    origin = fixes[0].time
    previous = None
    for fix in timeline(fixes, sites, nearest):
        t = (fix.time - origin).total_seconds()
        covered, wind, pressure = fields_at(fix, sites)
        higher, lower = wind > peak, pressure < low
        peak[higher], peak_at[higher] = wind[higher], t
        low[lower], low_at[lower] = pressure[lower], t

        if previous is not None:
            prev_t, prev_cover, prev_wind = previous
            dt = t - prev_t
            if dt <= STEP_SECONDS + 1e-6:
                # 相邻采样状态不同时取中点作为进出时刻，多次覆盖分别累计。
                middle = (prev_t + t) / 2
                first[~seen & covered & ~prev_cover] = middle
                last[prev_cover & ~covered] = middle
                seconds += (prev_cover * 0.5 + covered * 0.5) * dt
                if np.isfinite(prev_wind[0]) and np.isfinite(wind[0]):
                    valid_seconds += dt
                    strong_seconds += dt * (
                        0.5 * (prev_wind >= THRESHOLDS[0]) + 0.5 * (wind >= THRESHOLDS[0])
                    )
        seen |= covered
        previous = t, covered, wind
    last[covered] = np.nan

    def timestamp(offset):
        if np.isfinite(offset):
            return origin + timedelta(seconds=float(offset))
        return None

    def rounded(value):
        return round(float(value), 2) if np.isfinite(value) else None

    rows = []
    ring_count = sum(bool(r["rings"]) for r in observations)
    chords, indices, fractions, centers = nearest
    distances = 2 * EARTH_KM * np.arcsin(np.minimum(chords / 2, 1))
    for i, station in enumerate(stations):
        closest = closest_fields(fixes, indices[i], float(fractions[i]), centers[i], distances[i])
        hours = strong_seconds[i] / 3600 if valid_seconds else None
        score, grade = hazard(peak[i], hours)
        highest = 0
        wind_fields = {}
        for j, level in enumerate(LEVELS):
            known = not incomplete[j]
            if seen[j, i]:
                highest = level
            elif not known:
                highest = None
            wind_fields[f"wind_{level}_duration_h"] = (
                round(float(seconds[j, i] / 3600), 3) if known else None
            )
            wind_fields[f"wind_{level}_first_at"] = timestamp(first[j, i]) if known else None
            wind_fields[f"wind_{level}_last_at"] = timestamp(last[j, i]) if known else None
        rows.append(dict(
            typhoon_id=typhoon_id, station_id=station["id"], **closest,
            max_wind_level=highest, **wind_fields,
            estimated_max_wind_speed_ms=rounded(peak[i]),
            estimated_max_wind_at=timestamp(peak_at[i]) if np.isfinite(peak[i]) else None,
            estimated_min_pressure_hpa=rounded(low[i]),
            estimated_min_pressure_at=timestamp(low_at[i]) if np.isfinite(low[i]) else None,
            hazard_index=score, hazard_level=grade, observation_count=len(fixes),
            wind_radius_point_count=ring_count, calculation_version=VERSION,
        ))
    normalize_hazard_indices(rows)
    warnings = []
    if broken:
        warnings.append(f"{broken} 段实测间隔超过 6 小时，已断开")
    if incomplete.any():
        levels = "、".join(str(l) for l, bad in zip(LEVELS, incomplete) if bad)
        warnings.append(f"{levels} 级风圈资料不完整，累计时长及首末时间留空")
    if any(not np.isfinite(f.wind) or not np.isfinite(f.pressure) for f in fixes):
        warnings.append("部分风速或气压缺失")
    if not valid_seconds:
        warnings.append("没有可计算的连续风速时段，评分留空")
    if warnings:
        warnings.append("模型极值与评分仅基于可计算时段")
    return rows, warnings
