"""中央气象台实况、预报和风圈数据的共用解析逻辑。"""

from datetime import UTC, datetime, timedelta

WIND_LEVELS = {"30KTS": 7, "50KTS": 10, "64KTS": 12}


def observation_rows(data: dict, nmc_id: int) -> list:
    typhoon = data.get("typhoon")
    if not isinstance(typhoon, list) or len(typhoon) < 9:
        raise ValueError("详情缺少台风轨迹")
    if str(typhoon[0]) != str(nmc_id):
        raise ValueError(f"详情 ID {typhoon[0]} 与列表 ID {nmc_id} 不匹配")
    rows = typhoon[8]
    if not isinstance(rows, list) or not rows:
        raise ValueError("实测轨迹为空或格式异常")
    return rows


def point_time(timestamp: int | str) -> datetime:
    """中央气象台的 Unix 时间戳以毫秒表示，兼容秒级时间戳。"""
    value = int(timestamp)
    if abs(value) >= 100_000_000_000:
        return datetime.fromtimestamp(value / 1000, UTC)
    return datetime.fromtimestamp(value, UTC)


def position(values: list) -> dict:
    """按接口原值保留经纬度，包括超过 180° 的经度。"""
    lon, lat, pressure, wind = values
    if not (-180 <= float(lon) <= 360 and -90 <= float(lat) <= 90):
        raise ValueError(f"轨迹经纬度超出范围 {lon}, {lat}")
    return {
        "longitude": lon,
        "latitude": lat,
        "pressure_hpa": pressure,
        "wind_speed_ms": wind,
    }


def parse_wind_radii(point_id: int, rings: list | None) -> list[dict]:
    """每个实测点按风速阈值展开，四象限从东北开始顺时针排列。"""
    result = []
    for ring in rings or []:
        if not isinstance(ring, list) or len(ring) != 6:
            raise ValueError(f"实测点 {point_id} 风圈格式异常，内容为 {ring!r}")
        code, ne, se, sw, nw, source_id = ring
        if source_id != point_id:
            raise ValueError(f"实测点 {point_id} 与风圈所属点 {source_id} 不一致")
        if any(type(km) is not int or not 0 <= km <= 32767 for km in (ne, se, sw, nw)):
            raise ValueError(f"实测点 {point_id} 风圈半径异常，内容为 {ring!r}")
        result.append(
            {
                "nmc_point_id": point_id,
                "wind_code": code,
                "wind_level": WIND_LEVELS.get(code),
                "radius_ne_km": ne,
                "radius_se_km": se,
                "radius_sw_km": sw,
                "radius_nw_km": nw,
            }
        )
    return result


def split_tracks(data: dict, nmc_id: int) -> dict:
    observations = []
    forecasts = []
    wind_radii = []
    for index, row in enumerate(observation_rows(data, nmc_id)):
        if not isinstance(row, list) or len(row) < 11:
            raise ValueError(f"实测点 {index} 字段不完整")
        observed_at = point_time(row[2])
        wind_radii.extend(parse_wind_radii(row[0], row[10]))
        observations.append(
            {
                "nmc_point_id": row[0],
                "observed_at": observed_at.isoformat(),
                "intensity": row[3],
                **position(row[4:8]),
                "move_direction": row[8],
                "move_speed_kmh": row[9],
                "wind_radii": row[10],
            }
        )

        # 同一目标时间可能对应多个起报时次和机构，逐条保存。
        agencies = row[11] if len(row) > 11 else None
        if not agencies:
            continue
        if not isinstance(agencies, dict):
            raise TypeError(f"实测点 {index} 的预报机构格式异常")
        for agency, points in agencies.items():
            if points is None:
                continue
            if not isinstance(points, list):
                raise TypeError(f"{agency} 的预报列表格式异常")
            for point in points:
                if not isinstance(point, list) or len(point) < 6:
                    raise ValueError(f"{agency} 的预报点字段不完整")
                lead = int(point[0])
                if lead < 0 or lead > 32767:
                    raise ValueError(f"{agency} 的预报时效超出范围 {lead}")
                forecasts.append(
                    {
                        "nmc_point_id": row[0],
                        "agency": agency,
                        "base_time": observed_at.isoformat(),
                        "lead_hours": lead,
                        "valid_time": (observed_at + timedelta(hours=lead)).isoformat(),
                        **position(point[2:6]),
                        "intensity": point[7] if len(point) > 7 else None,
                    }
                )
    return {
        "nmc_id": nmc_id,
        "observations": observations,
        "forecasts": forecasts,
        "wind_radii": wind_radii,
    }
