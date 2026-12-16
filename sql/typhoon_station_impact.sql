-- PostgreSQL 19。应用层校验台风和站点的归属，按台风与站点组合覆盖重算结果。
BEGIN;

CREATE TABLE typhoon_station_impact (
    id                           varchar(36) PRIMARY KEY DEFAULT uuidv7()::varchar,
    typhoon_id                   varchar(36) NOT NULL,
    station_id                   varchar(36) NOT NULL,

    min_distance_km              numeric(10,3) CHECK (min_distance_km >= 0),
    closest_at                   timestamptz,
    closest_longitude            numeric(9,6) CHECK (closest_longitude BETWEEN -180 AND 360),
    closest_latitude             numeric(8,6) CHECK (closest_latitude BETWEEN -90 AND 90),
    closest_intensity            varchar(16),
    closest_pressure_hpa         numeric(7,2),
    closest_wind_speed_ms        numeric(6,2) CHECK (closest_wind_speed_ms >= 0),
    closest_move_speed_kmh       numeric(6,2) CHECK (closest_move_speed_kmh >= 0),

    max_wind_level               smallint CHECK (max_wind_level IN (0, 7, 10, 12)),
    wind_7_duration_h            numeric(10,3) CHECK (wind_7_duration_h >= 0),
    wind_10_duration_h           numeric(10,3) CHECK (wind_10_duration_h >= 0),
    wind_12_duration_h           numeric(10,3) CHECK (wind_12_duration_h >= 0),
    wind_7_first_at              timestamptz,
    wind_7_last_at               timestamptz,
    wind_10_first_at             timestamptz,
    wind_10_last_at              timestamptz,
    wind_12_first_at             timestamptz,
    wind_12_last_at              timestamptz,

    estimated_max_wind_speed_ms  numeric(6,2) CHECK (estimated_max_wind_speed_ms >= 0),
    estimated_max_wind_at        timestamptz,
    estimated_min_pressure_hpa   numeric(7,2),
    estimated_min_pressure_at    timestamptz,
    hazard_index                 numeric(10,4),
    hazard_index_normalized      numeric(7,6) CHECK (hazard_index_normalized BETWEEN 0 AND 1),
    hazard_level                 smallint,

    observation_count            integer NOT NULL CHECK (observation_count >= 0),
    wind_radius_point_count      integer NOT NULL CHECK (wind_radius_point_count BETWEEN 0 AND observation_count),
    calculation_version          varchar(32) NOT NULL,
    calculated_at                timestamptz NOT NULL DEFAULT CURRENT_TIMESTAMP,

    UNIQUE (typhoon_id, station_id),
    CHECK (wind_7_first_at <= wind_7_last_at),
    CHECK (wind_10_first_at <= wind_10_last_at),
    CHECK (wind_12_first_at <= wind_12_last_at)
);

COMMENT ON TABLE typhoon_station_impact IS '台风站点影响统计，每场台风对每个站点保留一条最新计算结果';
COMMENT ON COLUMN typhoon_station_impact.id IS '统计记录主键，重算时保持不变';
COMMENT ON COLUMN typhoon_station_impact.typhoon_id IS '所属台风记录主键，关联 typhoon_list.id';
COMMENT ON COLUMN typhoon_station_impact.station_id IS '站点记录主键，关联 station.id';

COMMENT ON COLUMN typhoon_station_impact.min_distance_km IS '台风中心沿实测轨迹到站点的最短距离，单位为千米';
COMMENT ON COLUMN typhoon_station_impact.closest_at IS '台风中心最接近站点的估算时刻';
COMMENT ON COLUMN typhoon_station_impact.closest_longitude IS '最接近站点时的台风中心经度，单位为度';
COMMENT ON COLUMN typhoon_station_impact.closest_latitude IS '最接近站点时的台风中心纬度，单位为度';
COMMENT ON COLUMN typhoon_station_impact.closest_intensity IS '最接近站点时的热带气旋强度等级代码';
COMMENT ON COLUMN typhoon_station_impact.closest_pressure_hpa IS '最接近站点时的台风中心气压，单位为百帕';
COMMENT ON COLUMN typhoon_station_impact.closest_wind_speed_ms IS '最接近站点时的台风中心附近最大风速，单位为米每秒';
COMMENT ON COLUMN typhoon_station_impact.closest_move_speed_kmh IS '最接近站点时的台风中心移动速度，单位为千米每小时';

COMMENT ON COLUMN typhoon_station_impact.max_wind_level IS '覆盖站点的最高风圈等级，7、10、12 表示风圈等级，0 表示均未覆盖，空值表示无法判定';
COMMENT ON COLUMN typhoon_station_impact.wind_7_duration_h IS '站点受 7 级及以上风圈覆盖的累计小时数，未覆盖为 0，资料不足留空';
COMMENT ON COLUMN typhoon_station_impact.wind_10_duration_h IS '站点受 10 级及以上风圈覆盖的累计小时数，未覆盖为 0，资料不足留空';
COMMENT ON COLUMN typhoon_station_impact.wind_12_duration_h IS '站点受 12 级及以上风圈覆盖的累计小时数，未覆盖为 0，资料不足留空';
COMMENT ON COLUMN typhoon_station_impact.wind_7_first_at IS '站点首次进入 7 级风圈的估算时刻';
COMMENT ON COLUMN typhoon_station_impact.wind_7_last_at IS '站点最后离开 7 级风圈的估算时刻';
COMMENT ON COLUMN typhoon_station_impact.wind_10_first_at IS '站点首次进入 10 级风圈的估算时刻';
COMMENT ON COLUMN typhoon_station_impact.wind_10_last_at IS '站点最后离开 10 级风圈的估算时刻';
COMMENT ON COLUMN typhoon_station_impact.wind_12_first_at IS '站点首次进入 12 级风圈的估算时刻';
COMMENT ON COLUMN typhoon_station_impact.wind_12_last_at IS '站点最后离开 12 级风圈的估算时刻';

COMMENT ON COLUMN typhoon_station_impact.estimated_max_wind_speed_ms IS '整场台风期间站点所在地的估算最大风速，单位为米每秒';
COMMENT ON COLUMN typhoon_station_impact.estimated_max_wind_at IS '站点所在地估算最大风速出现时刻';
COMMENT ON COLUMN typhoon_station_impact.estimated_min_pressure_hpa IS '整场台风期间站点所在地的估算最低气压，单位为百帕';
COMMENT ON COLUMN typhoon_station_impact.estimated_min_pressure_at IS '站点所在地估算最低气压出现时刻';
COMMENT ON COLUMN typhoon_station_impact.hazard_index IS '单场台风对站点的综合危险性指数';
COMMENT ON COLUMN typhoon_station_impact.hazard_index_normalized IS '单场台风各站点综合危险性指数的 Min-Max 归一化值，范围 0 至 1，有效指数相同时记 0，缺失时留空';
COMMENT ON COLUMN typhoon_station_impact.hazard_level IS '单场台风对站点的综合危险性等级';

COMMENT ON COLUMN typhoon_station_impact.observation_count IS '本场台风参与计算的实测轨迹点数';
COMMENT ON COLUMN typhoon_station_impact.wind_radius_point_count IS '参与计算的实测轨迹点中有风圈资料的点数，同一点多个等级只计一次';
COMMENT ON COLUMN typhoon_station_impact.calculation_version IS '当前结果使用的计算算法版本';
COMMENT ON COLUMN typhoon_station_impact.calculated_at IS '最近一次计算时间';

COMMIT;
