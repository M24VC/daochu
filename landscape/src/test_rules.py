"""Offline regression tests for failure recovery, procedural street rules and evidence."""

import io
import tempfile
import unittest
from unittest.mock import patch
import zipfile
from common import *
import rasterio as rio
from rasterio.transform import from_origin
import elevation_inputs as layers
from estimates import classify, eligible_edges
from clearance import road_widths, lower_structure
from collections import Counter


class Response:
    status_code = 200
    url = "https://example.invalid/test.zip"

    def __init__(self, data, kind):
        self.content = data
        self.headers = {"Content-Type": kind}

    def __enter__(self):
        return self

    def __exit__(self, *args):
        pass

    def raise_for_status(self):
        pass


class Inputs(unittest.TestCase):
    def test_lowland_sources(self):
        import lowland

        names = lowland.catalogue()
        self.assertEqual(sorted(names.values()), list(range(27)))
        cfg = read(ROOT / "sample/shared/lowland.json")
        for m in cfg["models"]:
            near, far = m["switchDistancesMeters"]
            self.assertTrue(0 < near < far)
            self.assertEqual(len(m["impostor"]["uvRects"]), 8)
            self.assertEqual(
                [x["texture"] for x in m["lods"]],
                ["leaves.webp", "leaves.webp", m["impostor"]["texture"]],
            )

    def test_terrace_protects_channel(self):
        from terraces import regrade

        z = np.tile(np.arange(20, dtype=np.int32) * 16, (20, 1))
        land = [(sh.box(15, 10, 65, 80), "house", "town")]
        with patch.multiple("terraces", E=0, N=0):
            result = regrade(z, land, [], [sh.box(15, 0, 26, 90)], sh.Polygon())
        np.testing.assert_array_equal(result[:, 3:6], z[:, 3:6])
        self.assertLess(result[7, 13], z[7, 13])
        self.assertLessEqual(np.max(abs(result - z)), 74)

    def test_ground_profile_crosses_tile_and_diagonal(self):
        from grade import finished_grade, wall_profile

        # A ridge lies on the shared diagonal, between the two low corners.
        z = np.array([[20, 60], [60, 20]])
        ring = [0, 0, 500, 500, 500, 460]
        self.assertEqual(finished_grade(z, [ring], 0, 0), 60)
        self.assertIn(20, list(wall_profile(z, [ring], 0, 0)))
        # The wall extends west of the owner tile. Sample the actual adjacent grid.
        z = np.zeros((2, 102), dtype=np.int32)
        z[:, 99] = 100
        self.assertEqual(finished_grade(z, [[-700, 0, 200, 0, 200, 100]], 500, 0), 100)

    def test_ground_honours_roads(self):
        from grade import bench_sites

        z = np.tile(np.arange(21, dtype=np.int32) * 5, (21, 1))
        buildings = [(sh.box(20, 20, 80, 80), "building", "town")]
        roads = [(sh.LineString([(0, 45), (100, 45)]), "residential", 5)]
        result = bench_sites(z, buildings, roads, [], {}, (0, 0), 500)
        np.testing.assert_array_equal(result[8:11], z[8:11])
        self.assertLess(np.ptp(result[14, 5:16]), np.ptp(z[14, 5:16]))

    def test_frontage_and_open_land(self):
        import dressing

        with patch.multiple(dressing, W=100, H=100, E=0, N=0):
            road = (sh.LineString([(0, 10), (100, 10)]), "residential", 5, False, 0, "road")
            house = (
                sh.box(30, 26, 60, 36),
                "building",
                "town",
                9,
                3,
                0,
                "context",
                [],
                {"fronts": [3]},
            )
            zones = [
                ("park", sh.box(5, 40, 22, 85)),
                ("school", sh.box(70, 40, 95, 85)),
                ("farmland", sh.box(30, 50, 60, 90)),
            ]
            cover = np.full((21, 21), 50, dtype="uint8")
            yard = dressing.make_yards([house], cover, [road], zones, [])
            self.assertEqual(yard.shape, (51, 51))
            self.assertEqual(yard.dtype, np.uint8)
            self.assertTrue(np.all(yard[6:14, 20] == 1))
            self.assertEqual(yard[32, 6] & 15, 8)
            self.assertEqual(yard[32, 40] & 15, 8)
            self.assertEqual(yard[32, 22] >> 4, 15)
            self.assertTrue(np.any(((yard >> 4) > 0) & ((yard >> 4) < 15)))
            self.assertNotEqual(yard[3, 40] & 15, 8)

    def test_maintenance_then_valid(self):
        with tempfile.TemporaryDirectory(dir=WORK / "tmp") as tmp, patch.object(
            layers, "DATA", Path(tmp)
        ):
            with patch.object(
                layers.SESSION, "get", return_value=Response(b"<html>down</html>", "text/html")
            ):
                self.assertFalse(layers.refresh("ghs"))
                self.assertFalse(layers.valid_cache("ghs"))
                self.assertFalse((Path(tmp) / "ghs.npy").exists())
            buf = io.BytesIO()
            with rio.MemoryFile() as mem:
                with mem.open(
                    driver="GTiff",
                    crs="EPSG:3826",
                    count=1,
                    dtype="float32",
                    width=W // 100,
                    height=H // 100,
                    transform=from_origin(E, N1, 100, 100),
                ) as ds:
                    ds.write(np.full((H // 100, W // 100), 12.0, dtype="float32"), 1)
                with zipfile.ZipFile(buf, "w") as z:
                    z.writestr("demo.tif", mem.read())
            with patch.object(
                layers.SESSION, "get", return_value=Response(buf.getvalue(), "application/zip")
            ) as http:
                self.assertTrue(layers.refresh("ghs"))
                self.assertTrue(http.called)
                self.assertTrue(layers.valid_cache("ghs"))
                self.assertEqual(float(np.load(Path(tmp) / "ghs.npy").mean()), 12.0)
                http.reset_mock()
                layers.refresh("ghs")
                http.assert_not_called()
                (Path(tmp) / "ghs.npy").write_bytes(b"corrupt")
                self.assertFalse(layers.valid_cache("ghs"))

    def test_mislabeled_payload(self):
        for blob in (b"<html>", b"PK\x03\x04bad"):
            with self.assertRaises(ValueError):
                layers.zip_raster(blob)
        zbuf = io.BytesIO()
        with zipfile.ZipFile(zbuf, "w") as z:
            z.writestr("bad.tif", b"<html>down</html>")
        with self.assertRaises(ValueError):
            layers.zip_raster(zbuf.getvalue())
        with self.assertRaises(ValueError):
            layers.validate_grid(np.array([np.nan, 0, -9999]))

    def test_class_and_frontage(self):
        p = sh.box(0, 0, 40, 13)
        street = sh.LineString([(-10, -4), (50, -4)])

        def fronts(ty):
            return eligible_edges(
                p, [(street, "residential", 5)], sh.STRtree([street]), ty, 0.82, ""
            )

        self.assertTrue(fronts("town"))
        for k in ["school", "factory", "station", "public", "temple", "tank"]:
            self.assertFalse(fronts(k))
        self.assertEqual(classify({"class": "school"}, p, True, None, ""), "school")
        self.assertEqual(classify({}, p, True, "industrial", ""), "factory")

    def test_station_without_special_identifier(self):
        track = sh.box(6, -6, 9, 59)
        p = sh.box(0, 0, 36, 50)
        stats = Counter()
        op, g, action = lower_structure(
            p,
            "arbitrary",
            {"building": "train_station"},
            "station",
            17,
            [(track, "rail", "example", 150)],
            {},
            stats,
        )
        self.assertEqual(action, "elevated")
        self.assertTrue(op["piers"])
        self.assertTrue(g.is_empty)
        for x, y in op["piers"]:
            self.assertFalse(track.intersects(sh.box(x - 0.38, y - 0.38, x + 0.38, y + 0.38)))

    def test_centreline_and_tagged_width(self):
        geom = sh.LineString([(0, 0), (80, 0)])
        rows = [
            (geom, "service", 3.8, 0, 0, "w1"),
            (geom, "residential", 5.5, 0, 0, "w2"),
            (geom, "rail", 3.2, 0, 0, "w3"),
        ]
        with patch("clearance.save"):
            result, _, _ = road_widths(
                rows,
                [(sh.box(10, 1, 70, 50), "id")],
                {"w1": {"service": "parking_aisle"}, "w2": {"width": "5.5"}},
            )
        self.assertTrue(all(r[0].equals_exact(geom, 0) for r in result))
        self.assertLess(result[0][2], 3.8)
        self.assertEqual(result[1][2], 5.5)
        self.assertEqual(result[2][2], 3.2)


if __name__ == "__main__":
    unittest.main()
