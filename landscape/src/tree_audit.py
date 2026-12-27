"""Reconstruct high-quality candidates from data and check their trunks against source geometry."""

from common import *
import gzip, msgpack, pickle


def noise(x, y):
    # Same 32-bit arithmetic as Math.imul, including the unsigned right shifts.
    mask = 0xFFFFFFFF
    t = ((x * 1597334677) ^ (y * 3812015801)) & mask
    t = ((t ^ (t >> 16)) * 2246822519) & mask
    return ((t ^ (t >> 13)) & mask) / 4294967296


def test():
    with open(PREPARED, "rb") as f:
        buildings, lines, land, water, props, zone, stats = pickle.load(f)
    layer = OUT / "region"
    index = read(layer / "index.json")
    trunks = []
    for i, j in index["tiles"]:
        tile = msgpack.unpackb(gzip.decompress((layer / f"{i}-{j}.bin").read_bytes()))
        blocked = np.unpackbits(np.frombuffer(tile["block"], np.uint8))[:10201].reshape(101, 101)
        cover = np.frombuffer(tile["cover"], np.uint8).reshape(101, 101)
        for v, u in np.argwhere(
            (blocked[:100, :100] == 0) & np.isin(cover[:100, :100], [10, 42, 30])
        ):
            x = int(u * 5 + i * 500)
            y = int(v * 5 + j * 500)
            chance = {10: index["planting"]["forest"], 42: 0.4, 30: 0.026}[cover[v, u]]
            if noise(x, y) > chance * index["levels"][2][5]:
                continue
            a = np.float32(u * 5 + noise(x + 3, y) * 3.6 - 1.8)
            b = np.float32(v * 5 + noise(y + 5, x) * 3.6 - 1.8)
            trunks.append([E + i * 500 + float(a), N + j * 500 + float(b)])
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


if __name__ == "__main__":
    test()
