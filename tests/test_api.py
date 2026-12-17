"""验证 HTTP 服务的响应格式。"""

import os
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import httpx
from rasterio.io import MemoryFile
from shapely import box
from sqlalchemy import create_engine
from sqlalchemy.exc import SQLAlchemyError

from typhoon_hazard_track import api, kriging


class ApiTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.client = httpx.AsyncClient(
            transport=httpx.ASGITransport(app=api.app), base_url="http://test"
        )
        self.addAsyncCleanup(self.client.aclose)
        self.output = Path(self.enterContext(TemporaryDirectory()))
        self.enterContext(patch.object(api, "OUTPUT_DIR", self.output))
        self.enterContext(patch.dict(os.environ, DB_PASSWORD="test-password"))
        self.engine = self.enterContext(patch.object(kriging, "database_engine"))
        self.url = "/api/typhoons/storm-1/hazard-geotiff"

    async def test_health(self):
        response = await self.client.get("/health")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.headers["content-type"], "application/json")
        self.assertEqual(response.json(), {"status": "ok"})
        self.engine.assert_not_called()

    async def test_download_matches_saved_geotiff(self):
        def database(password):
            engine = create_engine("sqlite://")
            with engine.begin() as connection:
                sql = connection.exec_driver_sql
                sql("ATTACH DATABASE ':memory:' AS typhoon")
                sql("CREATE TABLE typhoon.station(id, longitude, latitude)")
                sql("INSERT INTO typhoon.station VALUES "
                    "('a',113,23),('b',113.04,23),('c',113,23.04)")
                sql("CREATE TABLE typhoon.typhoon_station_impact("
                    "typhoon_id, station_id, hazard_index_normalized)")
                sql("INSERT INTO typhoon.typhoon_station_impact VALUES "
                    "('storm-1','a',0),('storm-1','b',0.7),('storm-1','c',1)")
            return engine

        self.engine.side_effect = database
        self.enterContext(patch.object(kriging, "load_boundary", return_value=box(113, 23, 113.04, 23.04)))
        for query, resolution in [("", 1000), ("?resolution_m=500", 500)]:
            filename = f"hazard_index_normalized_storm-1_{resolution}m.tif"
            path = self.output / filename
            path.write_bytes(b"previous export")
            response = await self.client.post(self.url + query)
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.headers["content-type"], "image/tiff")
            self.assertEqual(response.headers["content-disposition"], f'attachment; filename="{filename}"')
            self.assertEqual(response.content, path.read_bytes())
            with MemoryFile(response.content) as file, file.open() as dataset:
                self.assertEqual(dataset.res, (resolution, resolution))
                self.assertEqual(dataset.tags()["typhoon_id"], "storm-1")
        self.assertEqual(len(list(self.output.iterdir())), 2)
        response = await self.client.post("/api/typhoons/missing/hazard-geotiff")
        self.assertEqual(response.status_code, 404)
        self.assertIn("没有找到", response.json()["detail"])

    async def test_validation_and_missing_password(self):
        for url in [self.url + "?resolution_m=0", self.url.replace("storm-1", "bad.id")]:
            response = await self.client.post(url)
            self.assertEqual(response.status_code, 422)
        del os.environ["DB_PASSWORD"]
        response = await self.client.post(self.url)
        self.assertEqual(response.status_code, 503)
        self.engine.assert_not_called()
        self.assertEqual(list(self.output.iterdir()), [])

    async def test_query_error_preserves_previous_export(self):
        path = self.output / "hazard_index_normalized_storm-1_1000m.tif"
        path.write_bytes(b"previous export")
        self.engine.side_effect = SQLAlchemyError("test-password")
        response = await self.client.post(self.url)
        self.assertEqual(response.status_code, 503)
        self.assertNotIn("test-password", response.text)
        self.assertEqual(path.read_bytes(), b"previous export")
        self.assertEqual(list(self.output.iterdir()), [path])
