"""Deterministic, region-wide scatter. Pack roots only, never render geometry."""

from common import *
import math
from affine import Affine
from rasterio.features import rasterize
from scipy.ndimage import distance_transform_edt, gaussian_filter
from scipy.spatial import cKDTree


def catalogue():
    folder = ROOT / "sample/shared"
    manifest = read(folder / "lowland.json")
    for name, item in manifest["assets"].items():
        assert digest(folder / name) == item["sha256"] and item["license"] == "MIT", name
    models = manifest["models"]
    assert len(models) == 27 and all(len(m["lods"]) == 3 for m in models)
    return {m["id"][8:]: i for i, m in enumerate(models)}


def scatter(buildings, lines, water, zone, props, cover, z, yards, access, paved=(), islands=()):
    catalogue_ids = catalogue()
    order = [
        "acacia",
        "camphor",
        "tung",
        "bamboo",
        "areca",
        "banana",
        "mulberry",
        "shrub",
        "silvergrass",
    ]
    codes = np.array([[catalogue_ids[f"{k}_{i}"] for i in (1, 2, 3)] for k in order])

    def raster(items, step, margin=0):
        shape = (H // step + 1, W // step + 1)
        if not items:
            return np.zeros(shape, "uint8")
        return rasterize(
            [(p.buffer(margin, quad_segs=3) if margin else p, 1) for p in items],
            out_shape=shape,
            transform=Affine(step, 0, E - step / 2, 0, step, N - step / 2),
            all_touched=True,
            dtype="uint8",
        )

    def distance(mask):
        return distance_transform_edt(mask == 0) * 5 if mask.any() else np.full(z.shape, 1e4)

    roads = [l.buffer(w / 2, quad_segs=6) for l, k, w, *_ in lines]
    verge = distance(raster(roads, 5))
    bank = distance(raster(water, 5))
    paths = [
        sh.LineString(
            [
                (E + i * S + x, N + j * S + y),
                (E + i * S + x + math.cos(az) * run, N + j * S + y + math.sin(az) * run),
            ]
        ).buffer(0.8)
        for (i, j), items in access.items()
        for x, y, az, _, _, _, run in items
    ]
    forbidden = raster(roads + water + paths + [p for p, *_ in buildings] + [zone], 1, 0.82)
    for (i, j), items in props.items():
        for kind, a, b, *_ in items:
            x, y = round(i * S + a), round(j * S + b)
            r = 4 if kind in (2, 3, 11) else 2
            forbidden[max(y - r, 0) : y + r + 1, max(x - r, 0) : x + r + 1] = 1
    woods = cover == 10
    edge = distance(~woods)
    field = distance(np.isin(cover, [40, 42]))
    inner = distance(~np.isin(cover, [40, 42]))
    slope = np.hypot(*np.gradient(z / 20.0, 5))
    patch = gaussian_filter(np.random.default_rng(7351).normal(size=z.shape), 3)
    patch /= max(0.001, patch.std())
    # Continuous random points and a radial hard core, with no ownership by a grid slot.
    rng = np.random.default_rng(20261227)
    n = int(W * H * 0.079)
    x = rng.integers(0, W * 20, n, dtype=np.int32)
    y = rng.integers(0, H * 20, n, dtype=np.int32)
    free = forbidden == 0
    forbidden |= raster([*paved,*islands],1)
    ids = np.flatnonzero(~forbidden[(y + 10) // 20, (x + 10) // 20].astype(bool))
    x, y = x[ids], y[ids]
    q = ((y + 50) // 100, (x + 50) // 100)
    n = len(ids)
    land = cover[q]
    height = z[q] / 20
    rise = slope[q]
    clump = patch[q]
    forest = woods[q]
    sun = (edge[q] < 13) | (verge[q] < 12)
    wet = bank[q] < 12
    rural = (field[q] < 17) & (height < 160)
    cultivated = np.isin(land, [40, 42])
    bare = np.isin(land, [30, 60, 90])
    lot = yards[(y + 20) // 40, (x + 20) // 40] & 15
    margin = (cultivated & (inner[q] <= 6)) | (land == 42)
    allowed = ~np.isin(lot, [1, 2, 3, 5, 6, 9]) & (land != 80)
    density = np.where(
        forest,
        0.56 + 0.08 * clump + 0.10 * sun - 0.12 * (rise > 0.55),
        np.where(wet, 0.43, np.where(margin, 0.26, np.where(bare | np.isin(lot, [4, 7]), 0.18, 0))),
    )
    keep = (rng.random(n) < density * np.where(verge[q] < 5, 0.77, 1)) & allowed
    # Neighbouring plants share site preferences, not yaw or scale.
    weights = [
        forest * (3 + 3 * (rise > 0.18)),
        forest * (2.6 + 2 * (rise < 0.2) + 1.7 * wet),
        forest * (1.45 + 2.4 * (height > 80)),
        0.12 + 2.2 * wet + 1.6 * (clump > 0.8) + rural * 0.7,
        rural * (0.8 + 3 * (clump < -0.4)) + 0.08 * forest,
        0.08 + 1.5 * rural + 0.9 * wet,
        0.7 + 2.5 * wet + 0.6 * sun,
        0.5 + sun * 1.4 + 1.5 * bare,
        0.25 + sun * 1.9 + bare * 2.1 + margin * 0.9,
    ]
    fringe = forest & (verge[q] < 10)
    weights[7] += fringe * 4.3
    weights[8] += fringe * 4.7
    keep |= fringe & allowed & (rng.random(n) < 0.56)
    target = sum(weights) * rng.random(n)
    family = np.zeros(n, "uint8")
    for k in weights[:-1]:
        target -= k
        family += target > 0
    variant = rng.integers(0, 3, n)
    flower = (family == 2) & (variant == 2) & (rng.random(n) > 0.15)
    variant[flower] = 0
    kind = codes[family, variant]
    priority = rng.random(n)
    keep &= (rise < 1.2) & ~((family < 7) & (verge[q] < 4) & (land == 50))
    planted = []
    for island in islands:
        for offset,spacing,group in [(2.1,1.5,7),(6.5,13,1)]:
            inner = island.buffer(-offset)
            if inner.is_empty or inner.geom_type!='Polygon': continue
            run = inner.exterior
            for i in range(int(run.length/spacing)):
                pt = run.interpolate(i*spacing)
                a,b = round((pt.x-E)*20),round((pt.y-N)*20)
                if not free[(b+10)//20,(a+10)//20]: continue
                planted.append((a,b,group,codes[group,i%3]))
    if planted:
        u,v,g,m = np.array(planted).T
        x,y,family,kind = np.r_[x,u],np.r_[y,v],np.r_[family,g],np.r_[kind,m]
        priority = np.r_[priority,-np.ones(len(g))]
        keep = np.r_[keep,np.ones(len(g),bool)]
    idx = np.flatnonzero(keep)
    points = np.column_stack([x[idx], y[idx]]) / 20
    pairs = cKDTree(points).query_pairs(2.55, output_type="ndarray")
    a, b = pairs.T
    large = family[idx] < 7
    conflict = np.linalg.norm(points[a] - points[b], axis=1) < np.where(
        large[a] & large[b], 2.55, 1.08
    )
    lose = np.where(priority[idx[a]] > priority[idx[b]], a, b)[conflict]
    keep[idx[lose]] = False
    idx = np.flatnonzero(keep)
    # Sort for deterministic transport and compression. Coordinates are local 5 cm units.
    tile = (y[idx] // (20 * S)) * (W // S) + x[idx] // (20 * S)
    seq = np.lexsort((x[idx], y[idx], tile))
    idx = idx[seq]
    tile = tile[seq]
    records = np.column_stack(
        (x[idx] % (20 * S), y[idx] % (20 * S), kind[idx] + 256 * rng.integers(0, 256, len(idx)))
    ).astype("<u2")
    counts = np.bincount(kind[idx], minlength=27)
    save(WORK / "plants.json", {k: int(counts[i]) for k, i in catalogue_ids.items()})
    edges = np.searchsorted(tile, np.arange((W // S) * (H // S) + 1))
    return {
        (k % (W // S), k // (W // S)): records[a:b].tobytes()
        for k, (a, b) in enumerate(zip(edges, edges[1:]))
    }
