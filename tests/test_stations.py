import json
import tempfile
import unittest
from pathlib import Path

from shapely.geometry import Point, box, mapping

from typhoon_hazard_track.stations import generate_stations
from typhoon_hazard_track.coordinates import gcj02_to_wgs84, wgs84_to_gcj02


class StationGenerationTests(unittest.TestCase):
    def test_coordinate_model(self):
        # 常用正向模型的北京测试坐标，避免仅用相同实现往返自证。
        lon, lat = wgs84_to_gcj02(116.404, 39.915)
        self.assertAlmostEqual(lon, 116.41024449916938, places=9)
        self.assertAlmostEqual(lat, 39.91640428150164, places=9)
        for original in [(113.2644, 23.1291), (110.35, 21.27), (116.404, 39.915)]:
            restored = gcj02_to_wgs84(*wgs84_to_gcj02(*original))
            for actual, expected in zip(restored, original):
                self.assertAlmostEqual(actual, expected, places=8)
        self.assertEqual(gcj02_to_wgs84(0, 0), (0, 0))
        with self.assertRaises(ValueError):
            gcj02_to_wgs84(float("nan"), 23)

    def test_gcj_boundary_and_count(self):
        from shapely import transform
        from typhoon_hazard_track.coordinates import gcj02_coordinates_to_wgs84
        region = box(113.2, 23.1, 113.3, 23.2)
        converted = transform(region, gcj02_coordinates_to_wgs84, interleaved=False)
        document = {"type": "FeatureCollection", "features": [{
            "type": "Feature", "geometry": mapping(region),
            "properties": {"name": "测试区", "level": "district"}}]}
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "region.geojson"
            path.write_text(json.dumps(document))
            original_bytes = path.read_bytes()
            rows = generate_stations(path, 40, 42, "GCJ-02")
            self.assertEqual(len(rows), 40)
            self.assertEqual(rows, generate_stations(path, 40, 42, "GCJ-02"))
            self.assertEqual(path.read_bytes(), original_bytes)
            self.assertTrue(all(converted.covers(Point(float(r["longitude"]), float(r["latitude"]))) for r in rows))
            self.assertTrue(all(r["county"] == "测试区" for r in rows))

    def test_exact_repeatable_and_inside_with_hole(self):
        region = box(110, 21, 111, 22).difference(box(110.3, 21.3, 110.6, 21.6))
        document = {"type": "FeatureCollection", "features": [{
            "type": "Feature", "geometry": mapping(region),
            "properties": {"name": "测试区", "level": "district"}}]}
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "region.geojson"
            path.write_text(json.dumps(document))
            rows = generate_stations(path, 50, 42, "EPSG:4326")
            self.assertEqual(rows, generate_stations(path, 50, 42, "EPSG:4326"))
            self.assertEqual(len(rows), 50)
            self.assertEqual(len({r['station_code'] for r in rows}), 50)
            self.assertTrue(all(region.covers(Point(float(r['longitude']), float(r['latitude']))) for r in rows))
            self.assertTrue(all(r['county'] == '测试区' for r in rows))
            with self.assertRaises(ValueError):
                generate_stations(path, 0, 42, "EPSG:4326")


if __name__ == '__main__':
    unittest.main()
