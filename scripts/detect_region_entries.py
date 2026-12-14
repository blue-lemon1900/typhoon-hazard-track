"""仅从实测轨迹计算进入目标区域的候选事件并保存至登陆表。"""

import argparse
import os
from collections import defaultdict
from decimal import Decimal
from datetime import timezone
from pathlib import Path

from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from typhoon_hazard_track.database import database_engine
from typhoon_hazard_track.region_entries import detect_entries, load_boundary


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--geojson", type=Path, default=Path("data/geojson/广东省-省级.geojson"), help="GCJ-02 区域边界文件")
    parser.add_argument("--repair-geometries", action="store_true", help="允许在内存修复无效边界")
    args = parser.parse_args()
    password = os.environ.get("DB_PASSWORD")
    if not password:
        parser.error("请先设置 DB_PASSWORD 环境变量")
    engine = None
    try:
        boundary = load_boundary(args.geojson, args.repair_geometries)
        engine = database_engine(password)
        with engine.begin() as connection:
            connection.execute(text("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ"))
            connection.execute(text("SELECT pg_advisory_xact_lock(hashtext('typhoon.region_landfall'))"))
            storms = list(connection.execute(text("SELECT id, list_year, source_code, name_zh, name_en FROM typhoon.typhoon_list ORDER BY list_year, source_code, id")).mappings())
            observations = defaultdict(list)
            # 不按区域预筛实测点，保留区域外端点及完整时间顺序。
            for row in connection.execute(text("SELECT id, typhoon_id, observed_at, longitude, latitude, intensity, pressure_hpa, wind_speed_ms FROM typhoon.typhoon_observation ORDER BY typhoon_id, observed_at, id")).mappings():
                observations[row["typhoon_id"]].append(dict(row))
        storm_ids = {storm["id"] for storm in storms}
        if set(observations) - storm_ids:
            raise ValueError("存在找不到所属台风的实测记录，请核对关联数据")
        results = []
        initial = []
        missing = 0
        for storm in storms:
            rows = observations[storm["id"]]
            missing += not bool(rows)
            try:
                events, starts_inside = detect_entries(boundary, rows)
            except ValueError as exc:
                raise ValueError(f"台风 {storm['id']} 计算失败，{exc}") from exc
            label = f"{storm['list_year']} {storm['source_code']} {storm['name_zh'] or storm['name_en']}（ID {storm['id']}）"
            if events:
                results.append((storm, label, events))
            if starts_inside:
                initial.append(label)
        # 稳定事件键由相邻实测点及该线段上的进入序号组成。只维护本脚本标记的记录。
        generated = []
        for storm, label, events in results:
            province = args.geojson.stem.replace("-省级", "")
            for index, event in enumerate(events, 1):
                description = (
                    f"区域进入候选事件[{province}]，按实测点直线及时间比例估算；"
                    f"start_observation_id={event['start_id']};"
                    f"end_observation_id={event['end_id']};segment_entry={event['segment_entry']};"
                    "numeric_fields=linear_interpolation;intensity=nearest_observation"
                )
                generated.append({
                    "typhoon_id": storm["id"], "landfall_order": index,
                    "landfall_at": event["entered_at"],
                    "intensity": event["intensity"],
                    "pressure_hpa": event["pressure_hpa"].quantize(Decimal("0.01")) if event["pressure_hpa"] is not None else None,
                    "wind_speed_ms": event["wind_speed_ms"].quantize(Decimal("0.01")) if event["wind_speed_ms"] is not None else None,
                    "longitude": Decimal(str(event["longitude"])).quantize(Decimal("0.000001")),
                    "latitude": Decimal(str(event["latitude"])).quantize(Decimal("0.000001")),
                    "province": province, "city": None, "county": None,
                    "location_name": f"进入{province}行政区域（候选）",
                    "source_name": "typhoon_observation",
                    "source_description": description,
                })
        with engine.begin() as connection:
            connection.execute(text("SELECT pg_advisory_xact_lock(hashtext('typhoon.region_landfall'))"))
            existing = list(connection.execute(text("""
                SELECT id, typhoon_id, landfall_order, landfall_at, longitude, latitude,
                       intensity, pressure_hpa, wind_speed_ms, province, city, county, location_name, source_name, source_description
                FROM typhoon.typhoon_landfall
                WHERE source_name = 'typhoon_observation'
                  AND source_description LIKE '区域进入候选事件%'
            """)).mappings())
            existing_by_key = {}
            for record in existing:
                key = (record["typhoon_id"], record["source_description"])
                if key in existing_by_key:
                    raise ValueError(f"登陆表中脚本生成记录重复 {key}")
                existing_by_key[key] = record
            inserted = updated = skipped = 0
            for row in generated:
                key = (row["typhoon_id"], row["source_description"])
                old = existing_by_key.get(key)
                if old is None:
                    connection.execute(text("""
                        INSERT INTO typhoon.typhoon_landfall
                            (typhoon_id, landfall_order, landfall_at, longitude, latitude,
                             intensity, pressure_hpa, wind_speed_ms, province, city, county,
                             location_name, source_name, source_description)
                        VALUES
                            (:typhoon_id, :landfall_order, :landfall_at, :longitude, :latitude,
                             :intensity, :pressure_hpa, :wind_speed_ms, :province, :city, :county,
                             :location_name, :source_name, :source_description)
                    """), row)
                    inserted += 1
                else:
                    changes = {name: value for name, value in row.items() if old[name] != value}
                    if changes:
                        connection.execute(text("""
                            UPDATE typhoon.typhoon_landfall
                            SET landfall_order = :landfall_order, landfall_at = :landfall_at,
                                longitude = :longitude, latitude = :latitude,
                                intensity = :intensity, pressure_hpa = :pressure_hpa,
                                wind_speed_ms = :wind_speed_ms,
                                province = :province, city = :city, county = :county,
                                location_name = :location_name
                            WHERE id = :id
                        """), {**row, "id": old["id"]})
                        updated += 1
                    else:
                        skipped += 1
        print("进入区域候选事件，非已确认海岸登陆。时间为 UTC，位置为 WGS84。")
        print("相邻实测点按经纬度直线连接，时间按线段比例估算；仅接触边界不计入。")
        for storm, label, events in results:
            print(f"\n{label}")
            for index, event in enumerate(events, 1):
                print(f"  第 {index} 次进入 {event['entered_at'].astimezone(timezone.utc).isoformat()}，经度 {event['longitude']:.6f}，纬度 {event['latitude']:.6f}，强度 {event['intensity']}，气压 {event['pressure_hpa']} hPa，风速 {event['wind_speed_ms']} m/s")
                print(f"    实测区间 {event['start_at'].astimezone(timezone.utc).isoformat()} 至 {event['end_at'].astimezone(timezone.utc).isoformat()}，点 ID {event['start_id']} → {event['end_id']}")
        print(f"\n共检查 {len(storms)} 个台风，{len(results)} 个命中，{len(generated)} 个候选事件，{missing} 个无实测点。")
        print(f"登陆表写入完成：新增 {inserted} 条，更新 {updated} 条，未变化 {skipped} 条。")
        if initial:
            print("首个实测点已在区域内，无法据此确定进入时间的台风如下（不额外计入候选事件）。")
            for label in initial:
                print(f"  {label}")
    except (ValueError, KeyError, TypeError, OSError, SQLAlchemyError) as exc:
        raise SystemExit(f"计算失败，{str(exc).replace(password, '***')}") from None
    finally:
        if engine is not None:
            engine.dispose()


if __name__ == "__main__":
    main()
