"""Read back the published tile data. Geometric checks do not assume source completeness."""

from common import *
import pickle, msgpack, gzip, collections


def audit():
    with open(PREPARED, "rb") as f:
        build, ways, land, water, props, zone, stats = pickle.load(f)
    ids = []
    polys = []
    nan = 0
    layer = OUT / "region"
    invalid = []
    edges = {}
    gaps = 0
    for col, row in read(layer / "index.json")["tiles"]:
        path = layer / f"{col}-{row}.bin"
        t = msgpack.unpackb(gzip.decompress(path.read_bytes()))
        i, j = t["i"], t["j"]
        z = np.frombuffer(t["z"], dtype="<i2").reshape(101, 101).cumsum(axis=1)
        edges[i, j] = z
        nan += int((~np.isfinite(z)).sum())
        for id, ty, h, lv, seed, how, shared, rings, base in t["b"]:
            paths = [np.reshape(r, (-1, 2)) * 0.01 + [E + i * S, N + j * S] for r in rings]
            p = sh.Polygon(paths[0], paths[1:])
            ids.append(id)
            if not p.is_valid:
                invalid.append(id)
                p = sh.make_valid(p)
            polys.append(p)
            nan += int((~np.isfinite(sh.get_coordinates(p))).sum() + int(not np.isfinite(h)))
    for (i, j), z in edges.items():
        if (i + 1, j) in edges:
            gaps += int((z[:, -1] != edges[i + 1, j][:, 0]).sum())
        if (i, j + 1) in edges:
            gaps += int((z[-1] != edges[i, j + 1][0]).sum())
    geom = sh.STRtree(polys)
    overlap = []
    dupes = []
    zoneCount = 0
    for i, p in enumerate(polys):
        if p.intersects(zone):
            zoneCount += 1
        for j in geom.query(p, predicate="intersects"):
            if j <= i:
                continue
            q = polys[j]
            a = p.intersection(q).area
            ratio = a / (p.area + q.area - a)
            if ratio > 0.5:
                dupes.append([ids[i], ids[j], ratio])
            if a > 1:
                overlap.append([ids[i], ids[j], round(a, 3)])
    save(WORK / "overlap.json", overlap)
    hit = collections.defaultdict(set)
    center = collections.defaultdict(set)
    cats = collections.defaultdict(set)
    rows = []
    for l, k, w, b, _, key in ways:
        if b or w < 2.6:
            continue
        q = l.buffer(w / 2, cap_style=2)
        name = "rail" if k == "rail" else "road"
        for i in geom.query(q, predicate="intersects"):
            p = polys[i]
            a = p.intersection(q).area
            if a <= 0:
                continue
            id = ids[i]
            hit[name].add(id)
            cats[k].add(id)
            cross = p.intersection(l).length
            if cross > 0:
                center[name].add(id)
            rows.append([id, key, k, round(a, 3), round(cross, 3)])
    save(WORK / "verified-conflicts.json", rows)
    result = dict(
        tiles=len(edges),
        count=len(ids),
        duplicates=len(ids) - len(set(ids)),
        iou50=len(dupes),
        overlap1=len(overlap),
        nonfinite=nan,
        invalid=invalid,
        seams=gaps,
        restricted=zoneCount,
        road=len(hit["road"]),
        rail=len(hit["rail"]),
        crossRoad=len(center["road"]),
        crossRail=len(center["rail"]),
        byType={k: len(v) for k, v in cats.items()},
    )
    save(WORK / "audit.json", result)
    print(result)
    assert not any([nan, gaps, zoneCount, dupes, len(ids) - len(set(ids))])
    assert len(edges) == (W // S) * (H // S)


if __name__ == "__main__":
    audit()
