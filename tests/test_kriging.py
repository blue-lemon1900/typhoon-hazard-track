"""用内存数据库和临时 GeoTIFF 验证选样、插值及空间定位。"""

import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np
import rasterio
from pyproj import CRS, Transformer
from scipy.spatial import cKDTree
from shapely import box, transform
from sqlalchemy import create_engine

from typhoon_hazard_track.kriging import (
    CRS as OUTPUT_CRS,
    ordinary_kriging,
    read_samples,
    write_geotiff,
)


class SampleTests(unittest.TestCase):
    def test_read_one_storm(self):
        engine = create_engine("sqlite://")
        self.addCleanup(engine.dispose)
        with engine.begin() as con:
            sql = con.exec_driver_sql
            sql("ATTACH DATABASE ':memory:' AS typhoon")
            sql("CREATE TABLE typhoon.station(id, longitude, latitude)")
            sql("CREATE TABLE typhoon.typhoon_station_impact("
                "typhoon_id, station_id, hazard_index_normalized)")
            sql("INSERT INTO typhoon.station VALUES ('a',113,22),('b',114,23)")
            sql("INSERT INTO typhoon.typhoon_station_impact VALUES "
                "('t','a',0),('t','b',NULL),('other','a',1),('orphan','c',0.5)")
        samples, missing = read_samples(engine, "t")
        self.assertEqual(missing, 1)
        np.testing.assert_array_equal(samples, [[113, 22, 0]])
        with self.assertRaisesRegex(ValueError, "未关联"):
            read_samples(engine, "orphan")
        with self.assertRaisesRegex(ValueError, "没有找到"):
            read_samples(engine, "unknown")


class KrigingTests(unittest.TestCase):
    def test_exact_samples_and_symmetric_center(self):
        xy = np.array([[0, 0], [0, 1], [1, 0], [1, 1]])
        targets = np.vstack([xy, [0.5, 0.5]])
        values = np.array([0, 1, 0.25, 0.75])
        estimates = ordinary_kriging(cKDTree(xy), values, targets, scale=2)
        np.testing.assert_allclose(estimates, [*values, 0.5], atol=1e-12)

    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "index.tif"
        # 3 × 3 网格，中央像元位于孔洞，四角像元中心均为站点。
        inverse = Transformer.from_crs(OUTPUT_CRS, 4326, always_xy=True)
        area = box(500100, 500100, 502900, 502900).difference(
            box(501100, 501100, 501900, 501900)
        )
        self.boundary = transform(area, inverse.transform, interleaved=False)
        lon, lat = inverse.transform(
            [500500, 502500, 500500, 502500], [502500, 502500, 500500, 500500]
        )
        self.samples = np.column_stack((lon, lat, [0, 0.25, 0.75, 1]))

    def test_geo_reference_and_mask(self):
        width, height, valid, _ = write_geotiff(self.path, "t", self.samples, self.boundary)
        self.assertEqual((width, height, valid), (3, 3, 8))
        with rasterio.open(self.path) as src:
            self.assertEqual(src.driver, "GTiff")
            self.assertEqual(src.dtypes, ("float32",))
            self.assertEqual(src.descriptions, ("hazard_index_normalized",))
            self.assertEqual(src.tags()["typhoon_id"], "t")
            self.assertEqual(src.nodata, -9999)
            self.assertEqual(src.xy(0, 0), (500500, 502500))
            self.assertEqual(src.res, (1000, 1000))
            self.assertEqual(CRS.from_wkt(src.crs.to_wkt()), OUTPUT_CRS)
            data = src.read(1, masked=True)
            self.assertTrue(data.mask[1, 1])
            np.testing.assert_allclose(data[::2, ::2], [[0, 0.25], [0.75, 1]], atol=1e-6)
            self.assertTrue(0 <= data.min() <= data.max() <= 1)

    def test_constant_zero_and_custom_resolution(self):
        self.samples[:, 2] = 0
        write_geotiff(self.path, "t", self.samples, self.boundary, 500)
        with rasterio.open(self.path) as src:
            self.assertEqual(src.res, (500, 500))
            data = src.read(1, masked=True)
            self.assertEqual(data.count(), 32)
            self.assertTrue((data.compressed() == 0).all())

    def test_errors_preserve_file(self):
        self.path.write_bytes(b"existing")
        for samples, resolution in [
            (self.samples[:2], 1000),
            (self.samples[[0, 1, 1]], 1000),
            (self.samples, 0),
            (self.samples, 2000000),
        ]:
            with self.assertRaises(ValueError):
                write_geotiff(self.path, "t", samples, self.boundary, resolution)
        self.assertEqual(self.path.read_bytes(), b"existing")
        self.assertEqual(list(self.path.parent.iterdir()), [self.path])
