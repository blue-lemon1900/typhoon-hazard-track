-- PostgreSQL 19。应用层负责校验风圈所属的台风和实测轨迹点。
BEGIN;

CREATE TABLE typhoon_wind_radius (
    id              varchar(36) PRIMARY KEY DEFAULT uuidv7()::varchar,
    typhoon_id      varchar(36) NOT NULL,
    observation_id  varchar(36) NOT NULL,
    wind_code       varchar(16) NOT NULL,
    wind_level      smallint CHECK (wind_level > 0),
    radius_ne_km    smallint NOT NULL CHECK (radius_ne_km >= 0),
    radius_se_km    smallint NOT NULL CHECK (radius_se_km >= 0),
    radius_sw_km    smallint NOT NULL CHECK (radius_sw_km >= 0),
    radius_nw_km    smallint NOT NULL CHECK (radius_nw_km >= 0)
);

COMMENT ON TABLE typhoon_wind_radius IS '台风实测轨迹点风圈，每条记录对应一个风速阈值的四象限半径';
COMMENT ON COLUMN typhoon_wind_radius.id IS '风圈记录主键';
COMMENT ON COLUMN typhoon_wind_radius.typhoon_id IS '所属台风记录主键';
COMMENT ON COLUMN typhoon_wind_radius.observation_id IS '所属实测轨迹点主键';
COMMENT ON COLUMN typhoon_wind_radius.wind_code IS '风圈风速阈值代码，如 30KTS、50KTS、64KTS，单位为节';
COMMENT ON COLUMN typhoon_wind_radius.wind_level IS '风圈对应的风力等级，单位为级，未知等级留空';
COMMENT ON COLUMN typhoon_wind_radius.radius_ne_km IS '东北象限风圈半径，单位为千米';
COMMENT ON COLUMN typhoon_wind_radius.radius_se_km IS '东南象限风圈半径，单位为千米';
COMMENT ON COLUMN typhoon_wind_radius.radius_sw_km IS '西南象限风圈半径，单位为千米';
COMMENT ON COLUMN typhoon_wind_radius.radius_nw_km IS '西北象限风圈半径，单位为千米';

CREATE INDEX typhoon_wind_radius_point_idx
    ON typhoon_wind_radius (typhoon_id, observation_id, wind_code);

COMMIT;
