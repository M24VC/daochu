"""Verify published crossing locations against the source graph and culvert footprints."""

from collections import defaultdict, Counter
import gzip, msgpack, pickle, math
from common import *


def inspect():
    with PREPARED.open("rb") as f:
        buildings, ways, land, water, pts, zone, stats = pickle.load(f)
    # Build an undirected graph from consecutive source vertices, independent of way splits.
    neighbors = defaultdict(set)
    obstacles = [poly for poly, *_ in buildings] + [zone]
    roads = []
    for line, kind, w, bridge, *_ in ways:
        if bridge:
            continue
        obstacles.append(line.buffer(w / 2))
        if w < 3.5 or kind in (
            "rail",
            "service",
            "footway",
            "steps",
            "path",
            "cycleway",
            "track",
            "pedestrian",
        ):
            continue
        coords = [(round(x, 2), round(y, 2)) for x, y in line.coords]
        for x, y in zip(coords, coords[1:]):
            if x != y:
                neighbors[x].add(y)
                neighbors[y].add(x)
        if w >= 5.5:
            roads.append(line)
    graph = sh.STRtree([sh.Point(p) for p, n in neighbors.items() if len(n) >= 3])
    network = sh.STRtree(roads)
    blocked = sh.STRtree(obstacles)
    wet = sh.STRtree(water)
    counts = Counter()
    d = OUT / "region"
    distances = []
    for i, j in read(d / "index.json")["tiles"]:
        t = msgpack.unpackb(gzip.decompress((d / f"{i}-{j}.bin").read_bytes()))
        for x, y, az, width in t["joins"]:
            pt = sh.Point(x + E + S * i, y + N + S * j)
            assert len(network.query(pt, predicate="dwithin", distance=0.01))
            nearest = graph.geometries[graph.nearest(pt)]
            distances.append(pt.distance(nearest))
            counts["notAtJunction"] += int(pt.distance(nearest) > 10)
            counts["walks"] += 1
        for x, y, az, r in t["mouths"]:
            x += E + S * i
            y += N + S * j
            assert len(wet.query(sh.Point(x, y), predicate="dwithin", distance=0.01))
            dx, dy = math.cos(az), math.sin(az)
            a, b, c = (-1.49, 1.06, r + 0.29) if r else (-0.31, 0.31, 0.43)
            hull = sh.Polygon(
                [
                    (x + dx * s - dy * u, y + dy * s + dx * u)
                    for s, u in [(a, c), (b, c), (b, -c), (a, -c)]
                ]
            )
            counts["heads" if r else "grates"] += 1
            counts["mouthConflicts"] += int(len(blocked.query(hull, predicate="intersects")) > 0)
    result = dict(counts, maxJunctionDistance=round(max(distances, default=0), 3))
    print(result)
    save(WORK / "junction-audit.json", result)
    assert not counts["mouthConflicts"] and not counts["notAtJunction"]


if __name__ == "__main__":
    inspect()
