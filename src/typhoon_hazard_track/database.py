"""PostgreSQL 连接及现有四张表的 ORM 映射。"""

from datetime import datetime
from decimal import Decimal

from sqlalchemy import (
    BigInteger,
    DateTime,
    Engine,
    FetchedValue,
    Numeric,
    SmallInteger,
    String,
    create_engine,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


def database_engine(password: str) -> Engine:
    return create_engine(
        "postgresql+psycopg://",
        connect_args={
            "host": "192.168.129.163",
            "port": 5432,
            "dbname": "typhoon_hazard",
            "user": "typhoon_user",
            "password": password,
            "options": "-c search_path=typhoon,public",
            "sslmode": "disable",
            "connect_timeout": 10,
        },
        hide_parameters=True,
    )


class Base(DeclarativeBase):
    # 由表的 UUIDv7 默认值生成主键，flush 后通过 RETURNING 取回。
    id: Mapped[str] = mapped_column(
        String(36), primary_key=True, server_default=FetchedValue()
    )


class Typhoon(Base):
    __tablename__ = "typhoon_list"

    list_year: Mapped[int] = mapped_column(SmallInteger)
    nmc_id: Mapped[int] = mapped_column(BigInteger)
    name_en: Mapped[str] = mapped_column(String(64))
    name_zh: Mapped[str | None] = mapped_column(String(32))
    source_code: Mapped[str] = mapped_column(String(16))
    secondary_code: Mapped[str | None] = mapped_column(String(16))
    auxiliary_no: Mapped[int | None] = mapped_column(BigInteger)
    name_meaning: Mapped[str | None] = mapped_column(String(255))
    status: Mapped[int] = mapped_column(SmallInteger)


class TrackPoint:
    # geom 由 PostgreSQL 按原始经纬度生成。
    typhoon_id: Mapped[str] = mapped_column(String(36))
    longitude: Mapped[Decimal] = mapped_column(Numeric(9, 6))
    latitude: Mapped[Decimal] = mapped_column(Numeric(8, 6))
    intensity: Mapped[str | None] = mapped_column(String(16))
    pressure_hpa: Mapped[Decimal | None] = mapped_column(Numeric(7, 2))
    wind_speed_ms: Mapped[Decimal | None] = mapped_column(Numeric(6, 2))


class Observation(TrackPoint, Base):
    __tablename__ = "typhoon_observation"

    nmc_point_id: Mapped[int | None] = mapped_column(BigInteger)
    observed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    move_direction: Mapped[str | None] = mapped_column(String(16))
    move_speed_kmh: Mapped[Decimal | None] = mapped_column(Numeric(6, 2))
    wind_radii: Mapped[list | None] = mapped_column(JSONB(none_as_null=True))


class Forecast(TrackPoint, Base):
    __tablename__ = "typhoon_forecast"

    observation_id: Mapped[str] = mapped_column(String(36))
    agency: Mapped[str] = mapped_column(String(32))
    base_time: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    lead_hours: Mapped[int] = mapped_column(SmallInteger)
    valid_time: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class WindRadius(Base):
    __tablename__ = "typhoon_wind_radius"

    typhoon_id: Mapped[str] = mapped_column(String(36))
    observation_id: Mapped[str] = mapped_column(String(36))
    wind_code: Mapped[str] = mapped_column(String(16))
    wind_level: Mapped[int | None] = mapped_column(SmallInteger)
    radius_ne_km: Mapped[int] = mapped_column(SmallInteger)
    radius_se_km: Mapped[int] = mapped_column(SmallInteger)
    radius_sw_km: Mapped[int] = mapped_column(SmallInteger)
    radius_nw_km: Mapped[int] = mapped_column(SmallInteger)
