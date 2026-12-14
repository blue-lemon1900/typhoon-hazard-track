import unittest
from datetime import datetime, timedelta, timezone
from shapely.geometry import box
from typhoon_hazard_track.region_entries import detect_entries, segment_entries


class RegionEntryTests(unittest.TestCase):
    def test_crossing_both_endpoints_outside(self):
        self.assertEqual(segment_entries(box(0, 0, 2, 2), (-1, 1), (3, 1)), [(0.25, 0.0, 1.0)])

    def test_touch_and_follow_boundary(self):
        self.assertEqual(segment_entries(box(0, 0, 2, 2), (-1, 0), (3, 0)), [])
        self.assertEqual(segment_entries(box(0, 0, 2, 2), (-1, 1), (1, 3)), [])

    def test_hole_and_multiple_regions(self):
        boundary = box(0, 0, 4, 4).difference(box(1, 1, 3, 3))
        self.assertEqual(len(segment_entries(boundary, (-1, 2), (5, 2))), 2)

    def test_dateline(self):
        self.assertEqual(segment_entries(box(109, 20, 118, 26), (179, 23), (-179, 23)), [])

    def test_time_and_reentry(self):
        base = datetime(2024, 1, 1, tzinfo=timezone.utc)
        rows = [dict(id=str(i), longitude=x, latitude=1, observed_at=base + timedelta(hours=i),
                     intensity=code, pressure_hpa=pressure, wind_speed_ms=wind)
                for i, (x, code, pressure, wind) in enumerate([
                    (-1, "TS", 1000, 20), (1, "TY", 980, 40),
                    (3, "STS", 960, 60), (1, "TY", 940, 80)])]
        events, initial = detect_entries(box(0, 0, 2, 2), rows)
        self.assertFalse(initial)
        self.assertEqual(len(events), 2)
        self.assertEqual(events[0]['entered_at'], base + timedelta(minutes=30))
        self.assertEqual(events[0]['intensity'], "TS")
        self.assertEqual(events[0]['pressure_hpa'], 990)
        self.assertEqual(events[0]['wind_speed_ms'], 30)
        self.assertEqual(events[1]['intensity'], "STS")
        self.assertTrue(detect_entries(box(0, 0, 2, 2), rows[1:])[1])
        rows[1]['observed_at'] = base
        with self.assertRaises(ValueError):
            detect_entries(box(0, 0, 2, 2), rows)
