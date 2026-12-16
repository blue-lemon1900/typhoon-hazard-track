import unittest
from datetime import UTC, datetime, timedelta
from math import e

import numpy as np

from typhoon_hazard_track.impact_importer import COLUMNS
from typhoon_hazard_track.station_impact import (
    THRESHOLDS, compute_impacts, hazard, holland, make_fix, normalize_hazard_indices,
)

START = datetime(2026, 1, 1, tzinfo=UTC)


def fix(hour, lon=0, wind=20, rings=None):
    return dict(observed_at=START + timedelta(hours=hour), longitude=lon, latitude=0,
                wind_speed_ms=wind, pressure_hpa=980, intensity="TS", move_speed_kmh=20,
                rings={} if rings is None else rings)


def site(lon=0, lat=0):
    return dict(id=f"{lon},{lat}", longitude=lon, latitude=lat)


class ImpactTests(unittest.TestCase):
    def test_normalize_hazard_indices(self):
        for scores, expected in [
            ([20, None, 30, 50], [0, None, 0.333333, 1]),
            ([12, 12, None], [0, 0, None]),
            ([None, None], [None, None]),
            ([0, 20, 40], [0, 0.5, 1]),
        ]:
            with self.subTest(scores=scores):
                rows = [{"hazard_index": score} for score in scores]
                normalize_hazard_indices(rows)
                self.assertEqual([r["hazard_index_normalized"] for r in rows], expected)
                self.assertEqual([r["hazard_index"] for r in rows], scores)

    def test_midpoint_and_repeated_passage(self):
        track = [fix(i, x, rings={"30KTS": (100,) * 4})
                 for i, x in [(0, -2), (4, 2), (8, -2)]]
        track[1]["pressure_hpa"] = 960
        rows, warnings = compute_impacts("t", [site(), site(15)], track)
        self.assertFalse(warnings)
        near, far = rows
        self.assertEqual(set(near), set(COLUMNS))
        self.assertEqual(near["min_distance_km"], 0)
        self.assertEqual(near["closest_at"], START + timedelta(hours=2))
        self.assertEqual(near["closest_pressure_hpa"], 970)
        self.assertEqual(near["max_wind_level"], 7)
        self.assertAlmostEqual(near["wind_7_duration_h"], 3.6, delta=0.17)
        self.assertLess(near["wind_7_first_at"], near["closest_at"])
        self.assertGreater(near["wind_7_last_at"], START + timedelta(hours=6))
        self.assertEqual(far["wind_7_duration_h"], 0)
        self.assertEqual(far["max_wind_level"], 0)
        self.assertGreater(near["hazard_index"], far["hazard_index"])
        self.assertEqual(near["hazard_index_normalized"], 1)
        self.assertEqual(far["hazard_index_normalized"], 0)

    def test_quadrants_and_zero_radius(self):
        track = [fix(i, rings={"30KTS": (50, 0, 0, 50)}) for i in (0, 6)]
        sites = [site(.1, .1), site(.1, -.1), site(-.1, -.1), site(-.1, .1)]
        rows, _ = compute_impacts("t", sites, track)
        self.assertEqual([r["wind_7_duration_h"] for r in rows], [6, 0, 0, 6])
        self.assertIsNone(rows[0]["wind_7_first_at"])
        self.assertIsNone(rows[0]["wind_7_last_at"])

    def test_missing_ring_and_weak_storm(self):
        rows, warnings = compute_impacts("t", [site(.25)], [fix(0), fix(1)])
        self.assertTrue(warnings)
        row = rows[0]
        self.assertIsNone(row["wind_7_duration_h"])
        self.assertIsNone(row["max_wind_level"])
        self.assertEqual(row["wind_10_duration_h"], 0)
        self.assertIsNotNone(row["hazard_index"])
        self.assertEqual(row["hazard_index_normalized"], 0)
        self.assertEqual(row["wind_radius_point_count"], 0)

    def test_gap_and_no_wind(self):
        rows, warnings = compute_impacts("t", [site()], [fix(0, -2), fix(27, 2)])
        self.assertTrue(warnings)
        self.assertGreater(rows[0]["min_distance_km"], 220)
        self.assertIsNone(rows[0]["wind_12_duration_h"])
        self.assertIsNone(rows[0]["hazard_index"])
        self.assertIsNone(rows[0]["hazard_index_normalized"])
        track = [fix(0, wind=None), fix(1, wind=None)]
        rows, _ = compute_impacts("t", [site()], track)
        self.assertIsNone(rows[0]["estimated_max_wind_speed_ms"])
        self.assertIsNone(rows[0]["estimated_max_wind_at"])
        self.assertIsNone(rows[0]["hazard_level"])

    def test_dateline_and_bad_times(self):
        rows, _ = compute_impacts("t", [site(180)], [fix(0, 179), fix(2, 181)])
        self.assertEqual(rows[0]["min_distance_km"], 0)
        with self.assertRaises(ValueError):
            compute_impacts("t", [site()], [fix(0), fix(0)])

    def test_model_and_grade(self):
        winds, pressures = holland(np.array([0, 30]), 30, 50, 970)
        np.testing.assert_allclose(winds, [0, 50])
        np.testing.assert_allclose(pressures, [970, 970 + 40 / e])
        point = make_fix(fix(0, wind=30, rings={"30KTS": (150, 100, 0, 0)}))
        np.testing.assert_allclose(point.rmw[2:], 30)
        speeds, _ = holland(np.array([150, 100]), point.rmw[:2], 30, 970)
        np.testing.assert_allclose(speeds, THRESHOLDS[0])
        self.assertEqual(hazard(0, 0), (0, 1))
        self.assertEqual(hazard(50, 8), (80, 5))
        self.assertEqual(hazard(60, 48), (100, 5))
