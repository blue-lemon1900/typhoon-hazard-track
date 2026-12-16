"""读取入选台风的完整实测过程，在同一个事务中更新全部站点统计。"""

from sqlalchemy import text

from .station_impact import compute_impacts

STORMS = text("""
    SELECT t.id, t.source_code, t.name_zh, t.name_en
    FROM typhoon.typhoon_list t
    WHERE t.list_year = 2026 AND EXISTS (
        SELECT 1 FROM typhoon.typhoon_landfall l
        WHERE l.typhoon_id = t.id AND l.province = '广东省'
    )
    ORDER BY t.source_code, t.id
""")

OBSERVATIONS = text("""
    SELECT id, observed_at, longitude, latitude, intensity, pressure_hpa,
           wind_speed_ms, move_speed_kmh
    FROM typhoon.typhoon_observation
    WHERE typhoon_id = :tid ORDER BY observed_at, id
""")

RINGS = text("""
    SELECT observation_id, wind_code, radius_ne_km, radius_se_km, radius_sw_km, radius_nw_km
    FROM typhoon.typhoon_wind_radius WHERE typhoon_id = :tid
""")


def read_track(connection, tid):
    params = {"tid": tid}
    observations = {
        row["id"]: dict(row, rings={})
        for row in connection.execute(OBSERVATIONS, params).mappings()
    }
    for point_id, code, ne, se, sw, nw in connection.execute(RINGS, params):
        if point_id not in observations:
            raise ValueError(f"台风 {tid} 存在不属于该台风的风圈实测点 {point_id}")
        rings = observations[point_id]["rings"]
        if code in rings:
            raise ValueError(f"台风 {tid} 实测点 {point_id} 的 {code} 风圈重复")
        rings[code] = (ne, se, sw, nw)
    return list(observations.values())


# 列名均为程序常量。冲突更新保留 id，并覆盖上一轮无法沿用的旧指标。
COLUMNS = (
    "typhoon_id", "station_id", "min_distance_km", "closest_at",
    "closest_longitude", "closest_latitude", "closest_intensity",
    "closest_pressure_hpa", "closest_wind_speed_ms", "closest_move_speed_kmh",
    "max_wind_level", "wind_7_duration_h", "wind_10_duration_h", "wind_12_duration_h",
    "wind_7_first_at", "wind_7_last_at", "wind_10_first_at", "wind_10_last_at",
    "wind_12_first_at", "wind_12_last_at", "estimated_max_wind_speed_ms",
    "estimated_max_wind_at", "estimated_min_pressure_hpa", "estimated_min_pressure_at",
    "hazard_index", "hazard_index_normalized", "hazard_level", "observation_count", "wind_radius_point_count",
    "calculation_version",
)
UPSERT = text(f"""
    INSERT INTO typhoon.typhoon_station_impact ({', '.join(COLUMNS)}, calculated_at)
    VALUES ({', '.join(':' + col for col in COLUMNS)}, CURRENT_TIMESTAMP)
    ON CONFLICT (typhoon_id, station_id) DO UPDATE SET
        {', '.join(f'{col} = EXCLUDED.{col}' for col in COLUMNS[2:])},
        calculated_at = EXCLUDED.calculated_at
""")


def run_impacts(engine, dry_run=False):
    total = 0
    with engine.begin() as connection:
        if dry_run:
            connection.execute(text("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY"))
        else:
            connection.execute(text("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ"))
            locked = connection.scalar(text(
                "SELECT pg_try_advisory_xact_lock(hashtext('typhoon.station_impact'))"
            ))
            if not locked:
                raise ValueError("已有站点影响统计任务正在写入")
        storms = connection.execute(STORMS).mappings().all()
        if not storms:
            print("未找到 2026 年有广东省登陆记录的台风。")
            return 0
        stations = connection.execute(text(
            "SELECT id, longitude, latitude FROM typhoon.station ORDER BY id"
        )).mappings().all()
        print(f"选中 {len(storms)} 场台风，全部站点 {len(stations)} 个。")
        for storm in storms:
            tid = storm["id"]
            results, warnings = compute_impacts(tid, stations, read_track(connection, tid))
            scores = [r["hazard_index"] for r in results if r["hazard_index"] is not None]
            limits = f"{min(scores):.4f}–{max(scores):.4f}" if scores else "无"
            print(f"{storm['source_code']} {storm['name_zh'] or storm['name_en']} "
                  f"计算 {len(results)} 条，危险指数范围 {limits}。", flush=True)
            for warning in warnings:
                print(f"  提示：{warning}")
            if not dry_run:
                for start in range(0, len(results), 500):
                    connection.execute(UPSERT, results[start:start + 500])
            total += len(results)
    return total
