"""Reconstruct high-quality candidates from data and check their trunks against source geometry."""

from common import *
import gzip, msgpack, pickle


def test():
    with open(PREPARED, "rb") as f:
        buildings, lines, land, water, props, zone, stats = pickle.load(f)
    layer = OUT / "region"
    index = read(layer / "index.json")
    trunks = []
    for i, j in index["tiles"]:
        tile = msgpack.unpackb(gzip.decompress((layer / f"{i}-{j}.bin").read_bytes()))
        data = np.frombuffer(tile["plants"], dtype="<u2").reshape(-1, 3)
        assert np.all(data[:, :2] < S * 20) and np.all((data[:, 2] & 255) < 27)
        trunks.extend((data[:, :2] / 20 + [E + i * S, N + j * S]).tolist())
    results = dict(near_trunks=len(trunks))
    points = sh.points(trunks)
    for layer, geos in [
        ("building", [p for p, *_ in buildings]),
        ("road", [l.buffer(w / 2, quad_segs=8) for l, k, w, *_ in lines if k != "rail" and w >= 1]),
        ("rail", [l.buffer(w / 2, quad_segs=8) for l, k, w, *_ in lines if k == "rail"]),
        ("water", water),
        ("exclusion", [zone]),
    ]:
        hits, _ = sh.STRtree(geos).query(points, predicate="intersects")
        results[layer] = len(np.unique(hits))
    save(WORK / "tree-audit.json", results)
    print(results)
    assert not any(n for k, n in results.items() if k != "near_trunks")


if __name__ == "__main__":
    test()
