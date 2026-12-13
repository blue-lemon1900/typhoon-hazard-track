-- PostgreSQL 19。应用层负责校验 typhoon_id 对应的台风记录。
-- 一个台风可以保存多次登陆记录。
BEGIN;

CREATE EXTENSION IF NOT EXISTS postgis;

CREATE TABLE typhoon_landfall (
    id                  varchar(36) PRIMARY KEY DEFAULT uuidv7()::varchar,
    typhoon_id          varchar(36) NOT NULL,
    landfall_order      smallint NOT NULL CHECK (landfall_order > 0),
    landfall_at         timestamptz NOT NULL,
    longitude           numeric(9,6) NOT NULL CHECK (longitude BETWEEN -180 AND 360),
    latitude            numeric(8,6) NOT NULL CHECK (latitude BETWEEN -90 AND 90),
    province            varchar(64),
    city                varchar(64),
    county              varchar(64),
    location_name       varchar(255),
    intensity           varchar(16),
    pressure_hpa        numeric(7,2),
    wind_speed_ms       numeric(6,2),
    source_name         varchar(64),
    source_description  varchar(255),
    geom                geometry(Point, 4326) GENERATED ALWAYS AS (
        ST_SetSRID(
            ST_MakePoint(
                longitude::double precision,
                latitude::double precision
            ),
            4326
        )
    ) STORED
);

COMMENT ON TABLE typhoon_landfall IS '台风登陆事件明细，一个台风可有多次登陆';
COMMENT ON COLUMN typhoon_landfall.id IS '登陆事件主键';
COMMENT ON COLUMN typhoon_landfall.typhoon_id IS '所属台风记录主键';
COMMENT ON COLUMN typhoon_landfall.landfall_order IS '该台风的登陆序号，从 1 开始';
COMMENT ON COLUMN typhoon_landfall.landfall_at IS '登陆时间';
COMMENT ON COLUMN typhoon_landfall.longitude IS '登陆位置经度，单位为度';
COMMENT ON COLUMN typhoon_landfall.latitude IS '登陆位置纬度，单位为度，北纬为正';
COMMENT ON COLUMN typhoon_landfall.province IS '登陆省级行政区';
COMMENT ON COLUMN typhoon_landfall.city IS '登陆地市';
COMMENT ON COLUMN typhoon_landfall.county IS '登陆区县';
COMMENT ON COLUMN typhoon_landfall.location_name IS '来源中的登陆地点名称或描述';
COMMENT ON COLUMN typhoon_landfall.intensity IS '登陆时热带气旋强度等级代码';
COMMENT ON COLUMN typhoon_landfall.pressure_hpa IS '登陆时中心气压，单位为百帕';
COMMENT ON COLUMN typhoon_landfall.wind_speed_ms IS '登陆时中心附近最大风速，单位为米每秒';
COMMENT ON COLUMN typhoon_landfall.source_name IS '登陆信息来源名称';
COMMENT ON COLUMN typhoon_landfall.source_description IS '登陆信息来源原文或补充说明';
COMMENT ON COLUMN typhoon_landfall.geom IS '登陆位置，SRID 4326';

CREATE INDEX typhoon_landfall_typhoon_idx
    ON typhoon_landfall (typhoon_id, landfall_at);
CREATE INDEX typhoon_landfall_region_idx
    ON typhoon_landfall (province, city, county);
CREATE INDEX typhoon_landfall_geom_idx
    ON typhoon_landfall USING gist (geom);

COMMIT;
