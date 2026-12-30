"""Read back every street-kit placement and test the envelope of all three LODs."""

import pickle
from collections import Counter
from math import cos, sin, dist, floor
from shapely import affinity
from common import *
from ground_audit import load
from streetside import ground_limits, obstacles


def audit():
    manifest, tiles, z = load(OUT / "region")
    z *= 20
    assert manifest["layers"]["streetKit"]["confidence"] == "estimated"
    _, lines, _, water, nodes, zone, _ = pickle.load(PREPARED.open("rb"))
    lib = read(OUT / "shared/streetside.json")
    models = lib["models"]
    sizes = [
        (OUT / "shared" / name).stat().st_size
        for name in lib["bundles"] + ["street_objects.webp", "street_signs.webp", "streetside.json"]
    ]
    assert max(sizes) <= 1_000_000 and sum(sizes) <= 3_000_000 and len(models) == 45
    layers = [{k: t[f] for k, t in tiles.items()} for f in ("decor", "joins", "approaches", "plants")]
    avoid = obstacles(lines, water, zone, *layers, nodes)
    owners = {}
    garden = np.zeros((H // 2 + 1, W // 2 + 1), "u1")
    for (i, j), tile in tiles.items():
        garden[250 * j : 250 * j + 251, 250 * i : 250 * i + 251] = (
            np.frombuffer(tile["yard"], "u1").reshape(251, 251) & 15
        )
        for n, rec in enumerate(tile["b"]):
            rings = [np.reshape(r, (-1, 2)) * 0.01 + [E + i * S, N + j * S] for r in rec[7]]
            owners[i, j, n] = sh.Polygon(rings[0], rings[1:])
    houses = sh.STRtree(list(owners.values()))
    bounds = []
    heights = []
    paths = {}
    ground = set()
    heights_blade = []
    clearance = []
    lamps = lit = 0
    counts = Counter()
    ids = set()
    words = set()
    mounts = set()
    faults = dict(
        wall=0,
        unsupported=0,
        overlap=0,
        door=0,
        road=0,
        stairs=0,
        crossing=0,
        walkWidth=0,
        window=0,
        fixed=0,
        plants=0,
    )
    for (i, j), tile in tiles.items():
        for ident, u, v, h, a, s, on, owner, edge, slot, word in tile["streetKit"]:
            m = models[ident]
            kind = m["kind"]
            counts[kind] += 1
            ids.add(ident)
            assert not on or m["lamp"]
            lamps += m["lamp"]
            lit += on
            if m["sign"]:
                assert 0 <= word < len(lib["words"][m["sign"]["layout"]])
                words.add(word)
                assert owner >= 0 and tile["b"][owner][1] == "town"
            x = E + i * S + u
            y = N + j * S + v
            c, d = cos(a), sin(a)
            (l, b, k), (r, t, f) = m["bounds"]
            q = affinity.affine_transform(sh.box(l, k, r, f), [s * c, s * d, s * d, -s * c, x, y])
            assert REG.covers(q)
            bottom = h + s * b
            top = h + s * t
            idx = len(bounds)
            bounds.append(q)
            heights.append((bottom - (0.1 if m["solid"] else 0), top))
            if owner >= 0:
                p = owners[i, j, owner]
                _, ty, H0, lv, seed, _, shared, _, base, opts = tile["b"][owner]
                level = base / 20
            hits = houses.query(q, predicate="intersects")
            if m["anchor"] == "roof":
                assert (
                    edge == -2 and ty in ("town", "public") and not opts.get("clear") and not opts.get("fronts")
                )
                faults["wall"] += int(len(hits) != 1)
                faults["unsupported"] += int(
                    p.boundary.distance(q) < 0.47 or not p.covers(q) or abs(level + H0 - bottom) > 0.001
                )
                continue
            faults["wall"] += int(bool(len(hits)))
            for name, tree in avoid.items():
                if name == "door" and not m["solid"]:
                    continue
                faults[name] += int(
                    bool(tree.query(q, predicate="dwithin", distance=0.51 if name == "plants" else 0.001).size)
                )
            lo, hi = ground_limits(z, q)
            if m["anchor"] == "wall":
                arcade = opts.get("arcade")
                assert edge >= 0 and edge not in shared and lv >= 2
                if opts.get("clear"):
                    assert arcade and edge == arcade[0] and kind in ("fascia", "banner")
                    assert abs(h - level - opts["clear"] + .19) < .001
                key = (i, j, owner, edge, slot)
                assert key not in mounts
                mounts.add(key)
                start, end = list(p.exterior.coords)[edge : edge + 2]
                length = dist(start, end)
                count = arcade[1] if arcade else dict(opts.get("fronts", [])).get(edge, max(1, floor(length / 5 + 0.5)))
                step = length / count
                segment = sh.LineString([start, end])
                u = segment.project(sh.Point(x, y)) - slot * step
                faults["unsupported"] += int(
                    q.distance(segment) > 0.005 or abs(u - (0.34 if kind == "blade" else step / 2)) > 0.002
                )
                if kind == "blade":
                    heights_blade.append(bottom - hi)
                    faults["window"] += int(
                        u + l * s < 0.16 or u + r * s > 0.56 or bottom - hi < 3 or top > level + H0 - 0.2
                    )
                else:
                    faults["window"] += int(
                        bottom < level + min(2.54, H0 / lv - 0.58)
                        or top > level + max(3.56, H0 / lv)
                        or u + l * s < 0.16
                        or u + r * s > step
                    )
            else:
                assert m["solid"]
                ground.add(idx)
                faults["unsupported"] += int(bottom - lo > 0.10001 or bottom < hi - 0.00001)
                if kind == "trellis":
                    assert all(
                        garden[round((v - N) / 2), round((u - E) / 2)] == 7 for u, v in q.exterior.coords
                    )
                tree = avoid["road"]
                if len(tree):
                    clearance.append(q.distance(tree.geometries[tree.nearest(q)]))
                if kind != "trellis":
                    path = q.union(affinity.translate(q, 1.2 * d, -1.2 * c)).convex_hull
                    paths[idx] = path
                    faults["walkWidth"] += int(
                        any(
                            tree.query(path, predicate="intersects").size
                            for tree in (houses, avoid["fixed"], avoid["stairs"], avoid["plants"])
                        )
                    )
    tree = sh.STRtree(bounds)
    for a, b in zip(*tree.query(bounds, predicate="intersects")):
        if a < b and max(heights[a][0], heights[b][0]) < min(heights[a][1], heights[b][1]):
            faults["overlap"] += 1
    for i, path in paths.items():
        if any(j != i and j in ground for j in tree.query(path, predicate="intersects")):
            faults["walkWidth"] += 1
    result = dict(
        total=len(bounds),
        models=len(ids),
        types=counts,
        signWords=len(words),
        collisions=len(ground),
        lampBoxes=lamps,
        lit=lit,
        bladeClearance=min(heights_blade, default=None),
        walkClearance=min(clearance, default=None),
        assetBytes=sum(sizes),
        faults=faults,
    )
    save(WORK / "street-audit.json", result)
    print(result)
    assert not any(faults.values()) and min(clearance, default=2) >= 1.2


if __name__ == "__main__":
    audit()
