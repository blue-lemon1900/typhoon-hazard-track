-- PostgreSQL 19。
-- 站点基础信息表。站点的时序观测数据另行存放。
BEGIN;

CREATE EXTENSION IF NOT EXISTS postgis;

CREATE TABLE station (
    id              varchar(36) PRIMARY KEY DEFAULT uuidv7()::varchar,
    station_code    varchar(32) NOT NULL,
    station_name    varchar(128),
    longitude       numeric(9,6) NOT NULL CHECK (longitude BETWEEN -180 AND 360),
    latitude        numeric(8,6) NOT NULL CHECK (latitude BETWEEN -90 AND 90),
    province        varchar(64),
    city            varchar(64),
    county          varchar(64),
    elevation_m     numeric(8,2),
    station_type    varchar(32),
    status          smallint NOT NULL DEFAULT 1 CHECK (status IN (0, 1)),
    geom            geometry(Point, 4326) GENERATED ALWAYS AS (
        ST_SetSRID(
            ST_MakePoint(
                longitude::double precision,
                latitude::double precision
            ),
            4326
        )
    ) STORED
);

COMMENT ON TABLE station IS '气象站点基础信息';
COMMENT ON COLUMN station.id IS '站点记录主键，可传入雪花 ID 或 UUID，省略时自动生成 UUIDv7';
COMMENT ON COLUMN station.station_code IS '站点编号，保留来源中的前导零';
COMMENT ON COLUMN station.station_name IS '站点名称';
COMMENT ON COLUMN station.longitude IS '站点经度，单位为度';
COMMENT ON COLUMN station.latitude IS '站点纬度，单位为度，北纬为正';
COMMENT ON COLUMN station.province IS '站点所属省级行政区';
COMMENT ON COLUMN station.city IS '站点所属地市';
COMMENT ON COLUMN station.county IS '站点所属区县';
COMMENT ON COLUMN station.elevation_m IS '站点海拔高度，单位为米';
COMMENT ON COLUMN station.station_type IS '站点类型';
COMMENT ON COLUMN station.status IS '站点状态，0 表示停用，1 表示启用';
COMMENT ON COLUMN station.geom IS '站点空间位置，SRID 4326';

CREATE INDEX station_code_idx ON station (station_code);
CREATE INDEX station_region_idx ON station (province, city, county);
CREATE INDEX station_geom_idx ON station USING gist (geom);

COMMIT;
