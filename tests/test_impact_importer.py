"""在内存数据库验证筛选、批量写入及事务。PostgreSQL 专用会话指令由测试替代。"""

import unittest
from contextlib import redirect_stdout
from datetime import datetime
from decimal import Decimal
from io import StringIO
from pathlib import Path

from sqlalchemy import create_engine, event

from typhoon_hazard_track.impact_importer import run_impacts


class ImportTests(unittest.TestCase):
    def setUp(self):
        self.engine = create_engine("sqlite://")
        self.addCleanup(self.engine.dispose)
        self.commands = []

        @event.listens_for(self.engine, "connect")
        def timestamps(db, _):
            def convert(cursor, row):
                return tuple(datetime.fromisoformat(v) if col[0] == "observed_at" else v
                             for col, v in zip(cursor.description, row))
            db.row_factory = convert

        @event.listens_for(self.engine, "before_cursor_execute", retval=True)
        def sqlite_compat(connection, cursor, sql, args, context, many):
            self.commands.append(sql)
            if sql.startswith(("SET TRANSACTION", "SELECT pg_try_advisory")):
                return "SELECT 1", ()
            if many:
                args = [tuple(str(v) if isinstance(v, (Decimal, datetime)) else v for v in row)
                        for row in args]
            return sql, args

        ddl = (Path(__file__).resolve().parents[1] / "sql/typhoon_station_impact.sql").read_text()
        table = ddl[ddl.index("CREATE TABLE"):ddl.index("COMMENT ON TABLE")]
        table = table.replace("CREATE TABLE ", "CREATE TABLE typhoon.").replace(
            "uuidv7()::varchar", "(hex(randomblob(16)))"
        )
        with self.engine.begin() as con:
            sql = con.exec_driver_sql
            sql("ATTACH DATABASE ':memory:' AS typhoon")
            sql(table)
            sql("CREATE TABLE typhoon.station(id, longitude, latitude, status)")
            sql("INSERT INTO typhoon.station VALUES ('a',0,0,1),('b',50,0,0)")
            sql("CREATE TABLE typhoon.typhoon_list(id, list_year, source_code, name_zh, name_en)")
            sql("""INSERT INTO typhoon.typhoon_list VALUES
                ('t',2026,'2601','测试','TEST'),('x',2025,'2501',NULL,'OLD'),
                ('y',2026,'2602',NULL,'OTHER')""")
            sql("CREATE TABLE typhoon.typhoon_landfall(typhoon_id,province)")
            sql("""INSERT INTO typhoon.typhoon_landfall VALUES
                ('t','广东省'),('t','广东省'),('x','广东省'),('y','福建省')""")
            sql("""CREATE TABLE typhoon.typhoon_observation(
                id,typhoon_id,observed_at timestamp,longitude,latitude,intensity,
                pressure_hpa,wind_speed_ms,move_speed_kmh)""")
            sql("""INSERT INTO typhoon.typhoon_observation VALUES
                ('o1','t','2026-01-01 00:00:00',-1,0,'TS',980,20,15),
                ('o2','t','2026-01-01 03:00:00',1,0,'TS',980,20,15)""")
            sql("""CREATE TABLE typhoon.typhoon_wind_radius(
                typhoon_id, observation_id, wind_code, radius_ne_km, radius_se_km,
                radius_sw_km, radius_nw_km)""")
            sql("""INSERT INTO typhoon.typhoon_wind_radius VALUES
                ('t','o1','30KTS',100,100,100,100),('t','o2','30KTS',100,100,100,100)""")

    def records(self):
        with self.engine.connect() as con:
            return con.exec_driver_sql("""
                SELECT id,station_id,wind_7_duration_h,hazard_index_normalized
                FROM typhoon.typhoon_station_impact
                ORDER BY station_id
            """).all()

    def test_scope_dry_run_and_overwrite(self):
        with redirect_stdout(StringIO()):
            self.assertEqual(run_impacts(self.engine, dry_run=True), 2)
            self.assertTrue(any("READ ONLY" in sql for sql in self.commands))
            self.assertEqual(self.records(), [])
            self.assertEqual(run_impacts(self.engine), 2)
            original = self.records()
            self.assertGreater(original[0][2], 0)
            self.assertEqual(original[1][2], 0)
            self.assertEqual([r[3] for r in original], [1, 0])
            with self.engine.begin() as con:
                con.exec_driver_sql("DELETE FROM typhoon.typhoon_wind_radius")
                con.exec_driver_sql("UPDATE typhoon.typhoon_observation SET wind_speed_ms = NULL")
            self.assertEqual(run_impacts(self.engine), 2)
            self.assertEqual(self.records(), [(r[0], r[1], None, None) for r in original])

    def test_rollback_if_later_storm_has_no_track(self):
        with self.engine.begin() as con:
            con.exec_driver_sql("INSERT INTO typhoon.typhoon_landfall VALUES ('y','广东省')")
        with redirect_stdout(StringIO()), self.assertRaisesRegex(ValueError, "没有实测点"):
            run_impacts(self.engine)
        self.assertEqual(self.records(), [])
