-- PostgreSQL 19
-- 入库时将中央气象台的 stop 映射为 1，进行中的台风写入 0。
BEGIN;

CREATE TABLE typhoon_list (
    id              varchar(36)  PRIMARY KEY DEFAULT uuidv7()::varchar,
    list_year       smallint     NOT NULL CHECK (list_year BETWEEN 1000 AND 9999),
    nmc_id          bigint       NOT NULL,
    name_en         varchar(64)  NOT NULL,
    name_zh         varchar(32),
    source_code     varchar(16)  NOT NULL,
    secondary_code  varchar(16),
    auxiliary_no    bigint,
    name_meaning    varchar(255),
    status          smallint     NOT NULL CHECK (status IN (0, 1))
);

COMMENT ON TABLE typhoon_list IS '年度台风列表，含未命名的热带气旋';
COMMENT ON COLUMN typhoon_list.id IS '台风记录主键，可传入雪花 ID 或 UUID，省略时自动生成 UUIDv7';
COMMENT ON COLUMN typhoon_list.list_year IS '台风列表所属年份';
COMMENT ON COLUMN typhoon_list.nmc_id IS '中央气象台的台风记录 ID';
COMMENT ON COLUMN typhoon_list.name_en IS '台风英文名称，nameless 表示未命名';
COMMENT ON COLUMN typhoon_list.name_zh IS '台风中文名称或热带气旋类别';
COMMENT ON COLUMN typhoon_list.source_code IS '中央气象台提供的台风编号';
COMMENT ON COLUMN typhoon_list.secondary_code IS '中央气象台提供的第二组台风编号';
COMMENT ON COLUMN typhoon_list.auxiliary_no IS '中央气象台提供的辅助编号';
COMMENT ON COLUMN typhoon_list.name_meaning IS '台风名称的含义';
COMMENT ON COLUMN typhoon_list.status IS '台风状态，0 表示进行中，1 表示已结束';

COMMIT;
