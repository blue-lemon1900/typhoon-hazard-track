-- 连接 typhoon_hazard，以有权授权的建表角色执行。
BEGIN;

GRANT USAGE ON SCHEMA typhoon TO typhoon_user;

-- 覆盖 typhoon 模式下已有的所有表。
GRANT SELECT, INSERT, UPDATE, DELETE
    ON ALL TABLES IN SCHEMA typhoon TO typhoon_user;

-- 作用于当前角色后续创建的表。其他建表角色也需各自执行此语句一次。
ALTER DEFAULT PRIVILEGES IN SCHEMA typhoon
    GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO typhoon_user;

COMMIT;
