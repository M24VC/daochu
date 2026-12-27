"""Independent of the Overture raster-derived outlines, POIs are only a positional sanity check."""

from common import *
import osmium as osm
import pickle, random
from collections import Counter, defaultdict


def check():
    with open(PREPARED, "rb") as f:
        buildings, *rest = pickle.load(f)
    zone = rest[-2]
    source = read(DATA / "building.json")["rows"]
    ov = {r["id"] for r in source if all(v["dataset"] != "OpenStreetMap" for v in r["sources"])}
    objects = [(p, key) for p, key, *_ in buildings if key.split("-OVT-")[-1] in ov]
    tree = sh.STRtree([p for p, _ in objects])
    if not objects:
        raise ValueError("No independent Overture footprint candidates")
    points = defaultdict(list)
    all_nodes = 0
    proc = osm.FileProcessor(
        os.path.relpath(ROOT.parent / "data/osm_taiwan" / C["osm"]), osm.osm.NODE
    ).with_filter(osm.filter.KeyFilter("addr:housenumber", "shop", "office", "amenity", "tourism"))
    cover = np.load(DATA / "cover.npy")
    dtm = T.load(CITY)
    for node in proc:
        if not (BBOX[0] <= node.lon <= BBOX[2] and BBOX[1] <= node.lat <= BBOX[3]):
            continue
        if not (
            "addr:housenumber" in node.tags
            or "shop" in node.tags
            or "office" in node.tags
            or node.tags.get("amenity")
            in [
                "bank",
                "cafe",
                "restaurant",
                "dentist",
                "doctors",
                "pharmacy",
                "post_office",
                "clinic",
                "fast_food",
            ]
            or node.tags.get("tourism") in ["hotel", "motel"]
        ):
            continue
        x, y = FWD.transform(node.lon, node.lat)
        p = sh.Point(x, y)
        if zone.intersects(p) or not REG.contains(p):
            continue
        all_nodes += 1
        k = tree.nearest(p)
        foot, key = objects[k]
        delta = foot.distance(p)
        # Do not choose by residual. Sample the nearest candidate per point and deduplicate by feature id.
        i, j = int((x - E) / 10), int((y - N) / 10)
        s = cover[max(0, j - 10) : j + 11, max(0, i - 10) : i + 11]
        t = dtm.height(x, y)
        kind = (
            "hill"
            if t > 85
            else (
                "fringe"
                if (s == 50).mean() < 0.72
                else (
                    "core"
                    if abs(x - (E + W * 0.72)) < 850 and abs(y - (N + H * 0.32)) < 850
                    else "urban"
                )
            )
        )
        points[key].append(
            [kind, key, node.id, round(delta, 2), round(foot.centroid.distance(p), 2)]
        )
    rng = random.Random(20261227)
    pools = defaultdict(list)
    for key in sorted(points):
        row = rng.choice(points[key])
        pools[row[0]].append(row)
    for pool in pools.values():
        rng.shuffle(pool)
    out = []
    while len(out) < 100 and any(pools.values()):
        for pool in pools.values():
            if pool and len(out) < 100:
                out.append(pool.pop())
    if not out:
        raise ValueError("No independent point candidates")
    summary = dict(
        nodes=all_nodes,
        nearest=len(points),
        sample=len(out),
        strata=dict(Counter(r[0] for r in out)),
        inside=sum(r[3] == 0 for r in out),
        median=float(np.median([r[3] for r in out])),
        p90=round(float(np.percentile([r[3] for r in out], 90)), 2),
    )
    print(summary)
    save(WORK / "points.json", dict(summary=summary, sample=out))


if __name__ == "__main__":
    check()
