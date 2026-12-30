"""Read the built grids back and compare against an unmodified region directory.

Run before refreshing the sample, or pass the previous region as the first argument.
The comparison checks the collision data and samples contact at near terrain LOD.
"""

from pathlib import Path
import gzip
import sys

import msgpack
import numpy as np

from common import ROOT, OUT, WORK, read, save
from grade import terrain, wall_profile


def load(path):
    manifest = read(path / "index.json")
    e, n, x, y = manifest["bounds"]
    assert manifest["tile"] == 500
    z = np.full(((y - n) // 5 + 1, (x - e) // 5 + 1), np.nan)
    edges = {}
    tiles = {}
    for i, j in manifest["tiles"]:
        payload = gzip.decompress((path / f"{i}-{j}.bin").read_bytes())
        tile = msgpack.unpackb(payload)
        tiles[i, j] = tile
        window = z[j * 100 : j * 100 + 101, i * 100 : i * 100 + 101]
        elevations = np.frombuffer(tile["z"], "<i2").reshape(101, 101).cumsum(axis=1) / 20
        assert np.all(np.isnan(window) | (window == elevations)), "terrain seam"
        window[:] = elevations
        yard = np.frombuffer(tile["yard"], np.uint8).reshape(251, 251)
        for edge, values in [
            ((i, j, "v"), yard[:, 0]),
            ((i + 1, j, "v"), yard[:, -1]),
            ((i, j, "h"), yard[0]),
            ((i, j + 1, "h"), yard[-1]),
        ]:
            assert np.array_equal(values, edges.setdefault(edge, values)), "lot seam"
    assert np.isfinite(z).all()
    return manifest, tiles, z


def measure(manifest, tiles, z):
    new = "foundation" in manifest["layers"]
    records = []
    for (i, j), tile in tiles.items():
        local = z[j * 100 : j * 100 + 101, i * 100 : i * 100 + 101]
        for key, ty, h, lv, seed, how, shared, rings, base, opt in tile["b"]:
            # Prior Worker formula uses tile-clamped corner heights. The actual
            # terrain at the wall also includes the neighbouring tile.
            floor = base / 20
            if not new or "deck" in opt:
                high = max(
                    [floor] + [terrain(local, x / 100, y / 100) for r in rings for x, y in zip(r[::2], r[1::2])]
                )
                floor = min(floor + 0.7, high)
                if "deck" in opt:
                    floor = max(opt["deck"], high + opt["clear"])
            rings = opt.get("ground", rings)
            corner = max(
                terrain(z, 500 * i + x / 100, 500 * j + y / 100) for r in rings for x, y in zip(r[::2], r[1::2])
            )
            profile = list(wall_profile(z, rings, i * 500, j * 500))
            # Round only below the precision of stored centimetre coordinates.
            records.append(
                (
                    key,
                    round(float(corner - floor), 6),
                    round(float(max(profile) - floor), 6),
                    float(floor - min(profile)) if "deck" not in opt else 0,
                )
            )
    return dict(
        buildings=len(records),
        cornersOverHalf=sum(r[1] > 0.5 for r in records),
        wallsOverHalf=sum(r[2] > 0.5 for r in records),
        maxPenetration=max(0, max(r[2] for r in records)),
        exposedOverFour=sum(r[3] > 4 for r in records),
        maxExposed=round(max(r[3] for r in records), 3),
    )


def compare(before, after):
    a = load(before)
    b = load(after)
    assert a[0]["bounds"] == b[0]["bounds"] and a[0]["views"] == b[0]["views"] and a[1].keys() == b[1].keys()
    import shapely as sh

    counts = {"banksChanged": 0, "baseChanged": 0, "ways": 0, "decor": 0}
    for key, t in a[1].items():
        other = b[1][key]
        extra = {"plants", "approaches", "streetKit"}
        # Only contraction of inferred banks is allowed. Ring start order can change on clipping.
        if t["wet"] != other["wet"]:

            def wet(tile):
                rings = [[np.reshape(r, (-1, 2)) for r in body] for body in tile["wet"]]
                return sh.union_all([sh.make_valid(sh.Polygon(r[0], r[1:])) for r in rings])

            assert wet(t).buffer(2).covers(wet(other)) or not other["wet"]
            counts["banksChanged"] += 1
        for field in ("block", "cover"):
            old, new = [np.frombuffer(tile[field], np.uint8) for tile in (t, other)]
            if field == "cover":
                assert (old[old != new] == 80).all()
            else:
                assert ((old | new) == old).all()
        assert t.keys() - extra == other.keys() - extra
        assert extra <= other.keys() and len(other["plants"]) % 6 == 0
        assert all(len(v) == 7 and 0 < v[4] <= v[6] and v[5] > 0 for v in other["approaches"])
        for field in t.keys() - extra - {"yard", "z", "b", "wet", "block", "cover"}:
            assert t[field] == other[field], (key, field)
        for k in ("ways", "decor"):
            counts[k] += len(t[k])
        assert len(t["b"]) == len(other["b"])
        for l, r in zip(t["b"], other["b"]):
            assert (
                len(l) == len(r) == 10 and l[:8] == r[:8] and l[9] == r[9] and type(l[8]) is type(r[8]) is int
            )
            counts["baseChanged"] += int(l[8] != r[8])
    return dict(before=measure(*a), after=measure(*b), tiles=len(b[1]), **counts)


if __name__ == "__main__":
    baseline = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "sample/region"
    report = compare(baseline, OUT / "region")
    save(WORK / "ground-audit.json", report)
    print(report)
