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
