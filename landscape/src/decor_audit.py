"""Independently reconstruct the placement envelopes after messagepack round-trip."""

from common import *
import pickle, gzip, msgpack, math
from collections import Counter
from shapely import Point, Polygon
from dressing import MODELS


def audit():
    with open(PREPARED, "rb") as f:
        buildings, lines, land, water, nodes, zone, stats = pickle.load(f)
    scene = OUT / "region"
    kind = Counter()
    placements = []
    wires = []
    walks = 0
    for i, j in read(scene / "index.json")["tiles"]:
        t = msgpack.unpackb(gzip.decompress((scene / f"{i}-{j}.bin").read_bytes()))
        walks += len(t["joins"])
        assert len(t["yard"]) == 251 * 251
        for k, x, y, angle, tone, *rest in t["decor"]:
            kind[(MODELS + ["pot", "hedge"])[k]] += 1
            x += E + i * S
            y += N + j * S
            if rest:
                wires.append(sh.LineString([(x, y), (x + rest[0], y + rest[1])]))
            dx, dy = math.cos(angle), math.sin(angle)
            if k in (2, 3, 11):
                L, D = 5.45, 2.42
            elif k in (4, 5):
                L, D = 2.23, 1.05
            elif k in (6, 7):
                L = D = 1.24
            elif k >= 12:
                L = D = 0.85
            else:
                L = D = 0.58
            poly = Polygon(
                [
                    (x + dx * a - dy * b, y + dy * a + dx * b)
                    for a, b in [(-L / 2, -D / 2), (L / 2, -D / 2), (L / 2, D / 2), (-L / 2, D / 2)]
                ]
            )
            placements.append(poly)
    conflicts = {}
    outlines = [q[0] for q in buildings]
    for name, geoms in [
        (
            "roads",
            [l.buffer(w * 0.5, quad_segs=3) for l, k, w, b, *_ in lines if not b and k != "rail"],
        ),
        ("rails", [l.buffer(w * 0.5) for l, k, w, *_ in lines if k == "rail"]),
        ("buildings", outlines),
        ("water", water),
        ("restricted", [zone]),
        ("mappedDoor", [Point(*xy).buffer(2.15) for xy in read(PRIVATE / "doors.json")]),
        ("entries", [sh.from_geojson(k) for k in read(PRIVATE / "entry-access.json")]),
        ("signalNodes", [Point(x, y).buffer(4.9) for x, y, k in nodes]),
    ]:
        first, _ = sh.STRtree(geoms).query(placements, predicate="intersects")
        conflicts[name] = int(len(np.unique(first)))
    matches = sh.STRtree(placements).query(placements, predicate="intersects")
    conflicts["otherProp"] = int((matches[0] < matches[1]).sum())
    conflicts["wireBuilding"] = int(
        len(sh.STRtree(outlines).query(wires, predicate="intersects")[0])
    )
    info = dict(
        placed=len(placements), counts=dict(kind), wires=len(wires), walks=walks, contacts=conflicts
    )
    save(WORK / "decor-audit.json", info)
    print(info)
    assert not any(conflicts.values()), conflicts


if __name__ == "__main__":
    audit()
