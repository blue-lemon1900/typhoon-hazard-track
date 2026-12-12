-- PostgreSQL 19。应用层负责校验台风与轨迹点的归属关系。
-- 实测风圈明细表在 typhoon_wind_radius.sql 中创建。
BEGIN;

CREATE TABLE typhoon_observation (
    id              varchar(36) PRIMARY KEY DEFAULT uuidv7()::varchar,
    typhoon_id      varchar(36) NOT NULL,
    nmc_point_id    bigint,
    observed_at     timestamptz NOT NULL,
    longitude       numeric(9,6) NOT NULL CHECK (longitude BETWEEN -180 AND 360),
    latitude        numeric(8,6) NOT NULL CHECK (latitude BETWEEN -90 AND 90),
    intensity       varchar(16),
    pressure_hpa    numeric(7,2),
    wind_speed_ms   numeric(6,2),
    move_direction  varchar(16),
    move_speed_kmh  numeric(6,2),
    wind_radii      jsonb
);

COMMENT ON TABLE typhoon_observation IS '台风实测轨迹点';
COMMENT ON COLUMN typhoon_observation.id IS '实测轨迹点主键';
COMMENT ON COLUMN typhoon_observation.typhoon_id IS '所属台风记录主键';
COMMENT ON COLUMN typhoon_observation.nmc_point_id IS '中央气象台实测点标识';
COMMENT ON COLUMN typhoon_observation.observed_at IS '实测时间';
COMMENT ON COLUMN typhoon_observation.longitude IS '实测中心经度，单位为度，保留来源中超过 180 度的经度值';
COMMENT ON COLUMN typhoon_observation.latitude IS '实测中心纬度，单位为度，北纬为正';
COMMENT ON COLUMN typhoon_observation.intensity IS '实测热带气旋强度等级代码';
COMMENT ON COLUMN typhoon_observation.pressure_hpa IS '实测中心气压，单位为百帕';
COMMENT ON COLUMN typhoon_observation.wind_speed_ms IS '实测中心附近最大风速，单位为米每秒';
COMMENT ON COLUMN typhoon_observation.move_direction IS '台风中心移动方向';
COMMENT ON COLUMN typhoon_observation.move_speed_kmh IS '台风中心移动速度，单位为千米每小时';
COMMENT ON COLUMN typhoon_observation.wind_radii IS '实测风圈原始资料，分级半径见 typhoon_wind_radius';

CREATE INDEX typhoon_observation_time_idx ON typhoon_observation (typhoon_id, observed_at);

CREATE TABLE typhoon_forecast (
    id              varchar(36) PRIMARY KEY DEFAULT uuidv7()::varchar,
    typhoon_id      varchar(36) NOT NULL,
    observation_id  varchar(36) NOT NULL,
    agency          varchar(32) NOT NULL,
    base_time       timestamptz NOT NULL,
    lead_hours      smallint NOT NULL CHECK (lead_hours >= 0),
    valid_time      timestamptz NOT NULL,
    longitude       numeric(9,6) NOT NULL CHECK (longitude BETWEEN -180 AND 360),
    latitude        numeric(8,6) NOT NULL CHECK (latitude BETWEEN -90 AND 90),
    intensity       varchar(16),
    pressure_hpa    numeric(7,2),
    wind_speed_ms   numeric(6,2),
    CHECK (valid_time = base_time + lead_hours * INTERVAL '1 hour')
);

COMMENT ON TABLE typhoon_forecast IS '各机构在不同起报时次发布的台风预报轨迹点';
COMMENT ON COLUMN typhoon_forecast.id IS '预报轨迹点主键';
COMMENT ON COLUMN typhoon_forecast.typhoon_id IS '所属台风记录主键';
COMMENT ON COLUMN typhoon_forecast.observation_id IS '本次预报所关联的实测轨迹点主键';
COMMENT ON COLUMN typhoon_forecast.agency IS '预报机构代码';
COMMENT ON COLUMN typhoon_forecast.base_time IS '预报起算时间';
COMMENT ON COLUMN typhoon_forecast.lead_hours IS '从起报到预报生效的时长，单位为小时';
COMMENT ON COLUMN typhoon_forecast.valid_time IS '预报对应的目标时间';
COMMENT ON COLUMN typhoon_forecast.longitude IS '预报中心经度，单位为度，保留来源中超过 180 度的经度值';
COMMENT ON COLUMN typhoon_forecast.latitude IS '预报中心纬度，单位为度，北纬为正';
COMMENT ON COLUMN typhoon_forecast.intensity IS '预报热带气旋强度等级代码';
COMMENT ON COLUMN typhoon_forecast.pressure_hpa IS '预报中心气压，单位为百帕';
COMMENT ON COLUMN typhoon_forecast.wind_speed_ms IS '预报中心附近最大风速，单位为米每秒';

CREATE INDEX typhoon_forecast_run_idx ON typhoon_forecast (typhoon_id, agency, base_time, lead_hours);
CREATE INDEX typhoon_forecast_time_idx ON typhoon_forecast (typhoon_id, valid_time);

-- 已有两张轨迹表时，可单独在事务中执行以下空间字段和索引定义。
-- 点坐标直接取来源经纬度。框选时，选区经度需与轨迹使用相同的经度范围。
CREATE EXTENSION IF NOT EXISTS postgis;

ALTER TABLE typhoon_observation
    ADD COLUMN geom geometry(Point, 4326) GENERATED ALWAYS AS (
        ST_SetSRID(ST_MakePoint(longitude::double precision, latitude::double precision), 4326)
    ) STORED;

ALTER TABLE typhoon_forecast
    ADD COLUMN geom geometry(Point, 4326) GENERATED ALWAYS AS (
        ST_SetSRID(ST_MakePoint(longitude::double precision, latitude::double precision), 4326)
    ) STORED;

COMMENT ON COLUMN typhoon_observation.geom IS '实况中心位置，采用来源经纬度原值，SRID 4326';
COMMENT ON COLUMN typhoon_forecast.geom IS '预报中心位置，采用来源经纬度原值，SRID 4326';

CREATE INDEX typhoon_observation_geom_idx ON typhoon_observation USING gist (geom);
CREATE INDEX typhoon_forecast_geom_idx ON typhoon_forecast USING gist (geom);

COMMIT;
