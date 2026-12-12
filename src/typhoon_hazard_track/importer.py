"""在一个事务中补齐本地年度列表及轨迹详情。"""

from collections import Counter
from datetime import datetime
from decimal import Decimal
from pathlib import Path

from sqlalchemy import select, text
from sqlalchemy.orm import Session

from .database import Forecast, Observation, Typhoon, WindRadius, database_engine
from .nmc import decode_json
from .tracks import split_tracks


def read_storms(raw: Path):
    paths = sorted(raw.glob("list_[0-9][0-9][0-9][0-9].json"))
    if not paths:
        raise ValueError(f"{raw} 下缺少年度列表")
    for path in paths:
        year = int(path.stem[-4:])
        rows = decode_json(path.read_bytes()).get("typhoonList")
        if not isinstance(rows, list):
            raise TypeError(f"{path.name} 缺少台风列表")
        for index, row in enumerate(rows, start=1):
            if not isinstance(row, list) or len(row) != 8:
                raise ValueError(f"{path.name} 第 {index} 行格式异常")
            nmc_id, en, zh, code, secondary, auxiliary, meaning, state = row
            if state not in ("stop", "start"):
                raise ValueError(f"{path.name} 台风 {nmc_id} 的状态待确认 {state!r}")
            yield {
                "list_year": year,
                "nmc_id": int(nmc_id),
                "name_en": en,
                "name_zh": zh,
                "source_code": code,
                "secondary_code": secondary,
                "auxiliary_no": auxiliary,
                "name_meaning": meaning,
                "status": 1 if state == "stop" else 0,
            }


def point_values(row: dict) -> dict:
    """将 JSON 数值和时间转换为与数据库字段一致的类型，避免浮点误差。"""
    result = dict(row)
    for field in (
        "longitude",
        "latitude",
        "pressure_hpa",
        "wind_speed_ms",
        "move_speed_kmh",
    ):
        if result.get(field) is not None:
            result[field] = Decimal(str(result[field]))
    for field in ("observed_at", "base_time", "valid_time"):
        if field in result:
            result[field] = datetime.fromisoformat(result[field])
    return result


def fill_missing(session, model, condition, keys, rows, counts):
    """按当前台风范围比对，拒绝多条匹配或同键不同内容。"""
    existing = {}
    for record in session.scalars(select(model).where(condition)):
        key = tuple(getattr(record, field) for field in keys)
        if key in existing:
            raise ValueError(f"{model.__tablename__} 在库中存在重复匹配 {key}")
        existing[key] = record

    matched = {}
    for values in rows:
        key = tuple(values[field] for field in keys)
        record = existing.get(key)
        if record is None:
            record = model(**values)
            session.add(record)
            existing[key] = record
            counts[model]["新增"] += 1
        else:
            changes = [k for k, v in values.items() if getattr(record, k) != v]
            if changes:
                raise ValueError(
                    f"{model.__tablename__} {key} 内容冲突，字段 {', '.join(changes)}"
                )
            counts[model]["跳过"] += 1
        matched[key] = record
    session.flush()
    return matched


def import_tracks(session, storm, tracks, counts):
    typhoon_id = storm.id
    observations = fill_missing(
        session,
        Observation,
        Observation.typhoon_id == typhoon_id,
        ("nmc_point_id",),
        (
            dict(point_values(row), typhoon_id=typhoon_id)
            for row in tracks["observations"]
        ),
        counts,
    )
    # 来源实况点 ID 可跨台风重复，只能在本场已核对的实况点内查找。
    for model, group, keys in (
        (
            Forecast,
            "forecasts",
            ("observation_id", "agency", "base_time", "lead_hours"),
        ),
        (WindRadius, "wind_radii", ("observation_id", "wind_code")),
    ):
        rows = []
        for row in tracks[group]:
            values = point_values(row)
            source_id = values.pop("nmc_point_id")
            parent = observations.get((source_id,))
            if parent is None:
                raise ValueError(f"{group} 找不到对应实况点 {source_id}")
            rows.append(dict(values, typhoon_id=typhoon_id, observation_id=parent.id))
        if rows:
            fill_missing(
                session, model, model.typhoon_id == typhoon_id, keys, rows, counts
            )


def import_all(session: Session, raw: Path) -> dict:
    counts = {
        model: Counter() for model in (Typhoon, Observation, Forecast, WindRadius)
    }
    rows = list(read_storms(raw))
    if not rows:
        raise ValueError("本地年度列表为空")
    storms = fill_missing(
        session,
        Typhoon,
        Typhoon.nmc_id.in_([r["nmc_id"] for r in rows]),
        ("list_year", "nmc_id"),
        rows,
        counts,
    )
    for (year, nmc_id), storm in storms.items():
        path = raw / f"view_{nmc_id}.json"
        try:
            tracks = split_tracks(decode_json(path.read_bytes()), nmc_id)
            import_tracks(session, storm, tracks, counts)
        except (OSError, ValueError, TypeError, OverflowError) as exc:
            raise ValueError(f"{year} 年 {path.name} 导入失败，{exc}") from exc
    return counts


def run_import(password: str, raw: Path) -> None:
    engine = database_engine(password)
    try:
        with Session(engine) as session, session.begin():
            # 同一数据库的导入命令串行执行，避免同时检查后重复插入。
            session.execute(
                text("SELECT pg_advisory_xact_lock(hashtext('typhoon.import'))")
            )
            counts = import_all(session, raw)
    finally:
        engine.dispose()
    for model, stats in counts.items():
        print(f"{model.__tablename__} 新增 {stats['新增']} 条，跳过 {stats['跳过']} 条")
