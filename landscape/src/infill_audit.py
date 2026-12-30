"""Audit exported shells and arcade paths in metres, including across tile seams."""

import pickle
from collections import Counter
import numpy as np
import shapely as sh
from common import C, DATA, E, N, S, OUT, WORK, PREPARED, REG, save
from ground_audit import load
from infill import exclusions


def audit():
    manifest, tiles, z = load(OUT / "region")
    _, lines, land, water, signals, zone, _ = pickle.load(PREPARED.open("rb"))
    shells = []
    est = []
    arcades = []
    height = Counter()
    piers = 0
    assert manifest["layers"]["infill"]["confidence"] == "estimated"
    for (i, j), tile in tiles.items():
        for key, ty, h, lv, seed, how, shared, rings, base, opt in tile["b"]:

            def decode(r):
                return np.reshape(r, (-1, 2)) * 0.01 + [E + i * S, N + j * S]

            p = sh.Polygon(decode(rings[0]), [decode(r) for r in rings[1:]])
            assert p.is_valid and not p.is_empty
            derived = key.startswith(f'B-{C["code"]}-EST-')
            assert (how == "estimated") == derived
            height[how] += 1
            if derived:
                est.append(len(shells))
            if "arcade" in opt:
                edge, bays, posts = opt["arcade"]
                piers += posts
                assert posts >= 2 and opt["clear"] >= 2.9
                points = decode(rings[0])
                a, b = points[edge], points[(edge + 1) % len(points)]
                along = (b - a) / np.linalg.norm(b - a)
                normal = np.array([-along[1], along[0]]) * (1 if p.exterior.is_ccw else -1)
                run = sh.LineString(
                    [a + 0.55 * along + 1.55 * normal, b - 0.55 * along + 1.55 * normal]
                ).buffer(0.60, cap_style=2)
                parts = []
                index = 0
                for count in opt["islands"]:
                    rings2 = list(map(decode, opt["ground"][index : index + count]))
                    index += count
                    parts.append(sh.Polygon(rings2[0], rings2[1:]))
                assert REG.covers(run) and all(not part.intersects(run) for part in parts), key
                arcades.append((len(shells), run))
            shells.append(p)
    tree = sh.STRtree(shells)
    new = tree.geometries.take(est)
    a, b = tree.query(new, predicate="intersects")
    faults = Counter(overlap=sum(int(est[x] != y) for x, y in zip(a, b)))
    faults["arcade"] = sum(
        int(any(t != owner for t in tree.query(p, predicate="intersects"))) for owner, p in arcades
    )
    for name, geoms in [
        ("roads", [l.buffer(w / 2) for l, k, w, *_ in lines if k != "rail"]),
        ("rail", [l.buffer(w / 2) for l, k, w, *_ in lines if k == "rail"]),
        ("water", water),
        ("parking", [p for k, p in land if k == "parking"]),
        ("landAndCover", exclusions([], land, [], zone, np.load(DATA / "cover.npy"))),
    ]:
        faults[name] = len(np.unique(sh.STRtree(geoms).query(new, predicate="intersects")[0]))
    result = dict(
        total=len(shells),
        estimated=len(est),
        arcades=len(arcades),
        columns=piers,
        faults=dict(faults),
        heights=dict(height),
    )
    save(WORK / "infill-audit.json", result)
    print(result)
    assert not any(faults.values()), faults


if __name__ == "__main__":
    audit()
