"""Build only regional data. All visible meshes are made at runtime."""

from common import *
from inventory import collect, parts, LineString, Point
from scipy.ndimage import gaussian_filter, minimum_filter
from rasterio.features import rasterize
from affine import Affine
import math, random, time, pickle, msgpack, gzip, struct, zlib


def write(path, payload):
    raw = msgpack.packb(payload, use_bin_type=True)
    path.write_bytes(gzip.compress(raw, compresslevel=6, mtime=0))
    return path.stat().st_size


def ground(buildings, lines, land, water, zone):
    grid = np.meshgrid(np.arange(E, E1 + 1, 5), np.arange(N, N1 + 1, 5))
    dem = T.load(CITY)
    h = gaussian_filter(dem.heights(*grid), 1.0)
    assert np.isfinite(h).all()

    def burn(items, step=5, all_touched=False):
        if not items:
            return np.zeros((H // step + 1, W // step + 1), dtype=np.uint8)
        return rasterize(
            items,
            out_shape=(H // step + 1, W // step + 1),
            transform=Affine(step, 0, E - step / 2, 0, step, N - step / 2),
            dtype="uint8",
            all_touched=all_touched,
        )

    cover = np.pad(
        np.repeat(np.repeat(np.load(DATA / "cover.npy"), 2, axis=0), 2, axis=1),
        ((0, 1), (0, 1)),
        mode="edge",
    )
    rules = {
        "farmland": 40,
        "orchard": 42,
        "forest": 10,
        "wood": 10,
        "meadow": 30,
        "grass": 30,
        "park": 30,
        "industrial": 50,
        "school": 50,
        "residential": 50,
        "pitch": 30,
        "railway": 60,
    }
    use = burn([(p, rules[k]) for k, p in land if k in rules])
    cover[use > 0] = use[use > 0]
    # Grade only where footprints or surface corridors exist. Keep DTM relief elsewhere.
    shapes = [
        (l.buffer(w / 2 + 0.5, quad_segs=2), 1) for l, k, w, b, *_ in lines if w >= 1 and not b
    ]
    pad = burn([(p, j % 254 + 1) for j, (p, *_) in enumerate(buildings)])
    road = burn(shapes).astype(bool)
    hf = gaussian_filter(h, 1.9)
    flat = h.copy()
    for p, *_ in buildings:
        x, y = p.representative_point().coords[0]
        i = round((x - E) / 5)
        j = round((y - N) / 5)
        x0, y0, x1, y1 = p.bounds
        u = slice(max(0, math.floor((x0 - E) / 5)), math.ceil((x1 - E) / 5) + 1)
        v = slice(max(0, math.floor((y0 - N) / 5)), math.ceil((y1 - N) / 5) + 1)
        mask = sh.contains_xy(p, grid[0][v, u], grid[1][v, u])
        flat[v, u][mask] = h[j, i]
    h = gaussian_filter(np.where(road, hf, flat), 0.58)
    wet = burn([(p, 1) for p in water]).astype(bool)
    cover[wet] = 80
    # Reduce steep banks inside wide water polygons, keeping upstream/downstream gradients.
    channel = gaussian_filter(minimum_filter(h, 7), 2.4) - 0.75
    bed = np.maximum(h - 3.5, channel)
    blend = gaussian_filter(wet.astype(float), 0.72)
    h = h * (1 - blend) + blend * bed
    tree_block = burn(
        [(p.buffer(2), 1) for p, *_ in buildings]
        + [(l.buffer(w / 2 + 2), 1) for l, k, w, *_ in lines]
        + [(p.buffer(2), 1) for p in water]
        + ([(zone, 1)] if not zone.is_empty else []),
        all_touched=True,
    )
    cover[(pad > 0) & ~wet] = 50
    heights = np.rint(h * 20).astype("<i4")
    return heights, cover, tree_block


def view(line, t=0.5, alt=1.65, pitch=0):
    p = line.interpolate(t, normalized=True)
    d = line.length * t
    a = line.interpolate(max(0, d - 4))
    b = line.interpolate(min(line.length, d + 4))
    return [
        round(p.x - E, 3),
        round(p.y - N, 3),
        round(math.degrees(math.atan2(b.x - a.x, b.y - a.y)), 2),
        alt,
        pitch,
    ]


def cameras(lines, stats, tiles, pilot):
    roads = [
        (l, k, w)
        for l, k, w, b, *_ in lines
        if k not in ["rail", "steps", "footway", "cycleway", "path"]
        and w >= 2.5
        and l.length > 1
        and not b
    ]
    shots = []
    for i, t in enumerate(stats["pilots"]):
        x = E + t[0] * S
        y = N + t[1] * S
        box = sh.box(x + 95, y + 95, x + 405, y + 405)
        choices = [
            (a.length + 25 * w, a)
            for l, k, w in roads
            if box.intersects(l)
            for a in parts(l.intersection(box), LineString)
        ]
        choices.sort(key=lambda a: -a[0])
        if not choices:
            # Another sample may have usable roads near the tile edge only.
            cell = sh.box(x, y, x + S, y + S)
            choices = [
                (a.length, a)
                for l, k, w in roads
                if cell.intersects(l)
                for a in parts(l.intersection(cell), LineString)
            ]
            choices.sort(key=lambda item: -item[0])
        l = choices[0][1]
        if pilot:
            shots.append(view(l, 0.5, [3, 32, 45][i], [-6, -21, -22][i]))
            continue
        for k in range(4 if i == 0 else 3):
            shots.append(
                view(
                    choices[k % len(choices)][1],
                    (0.35 + 0.17 * k),
                    [1.65, 15, 29][i],
                    [-2, -15, -13][i],
                )
            )
    if not pilot:
        shots.extend([[W * 0.5, H * 0.36, 35, 530, -34], [W * 0.62, H * 0.58, 260, 760, -42]])
        rng = random.Random(20261227)
        lengths = [l.length for l, *_ in roads]
        for _ in range(20):
            l = rng.choices(roads, weights=lengths, k=1)[0][0]
            v = view(l, rng.random())
            if rng.random() < 0.5:
                v[2] += 180
            shots.append(v)
    return shots


def make(pilot=False, refresh=True):
    start = time.perf_counter()
    if refresh:
        collect()
    with open(PREPARED, "rb") as f:
        buildings, lines, land, water, props, zone, stats = pickle.load(f)
    zs, cover, block = ground(buildings, lines, land, water, zone)
    tiles = (
        [t[:2] for t in stats["pilots"]]
        if pilot
        else [[i, j] for j in range(H // S) for i in range(W // S)]
    )
    out = OUT / ("pilot" if pilot else "region")
    out.mkdir(exist_ok=True)
    groups = {(i, j): [] for i, j in tiles}
    bins = sh.STRtree([l[0] for l in lines])
    active = []
    for p, ident, ty, h, lv, seed, how, shared in buildings:
        x, y = p.representative_point().coords[0]
        i = min(W // S - 1, int((x - E) // S))
        j = min(H // S - 1, int((y - N) // S))
        if (i, j) not in groups:
            continue

        def encode(r):
            return [
                c
                for a, b in list(r.coords)[:-1]
                for c in (round((a - E - i * S) * 100), round((b - N - j * S) * 100))
            ]

        rings = [encode(p.exterior)] + [encode(a) for a in p.interiors]
        groups[i, j].append(
            [
                ident,
                ty,
                h,
                lv,
                seed,
                how,
                shared,
                rings,
                int(zs[round((y - N) / 5), round((x - E) / 5)]),
            ]
        )
        active.append(ident)
    wt = sh.STRtree(water)
    sizes = {}
    seams = 0
    dig = hashlib.sha256()
    for i, j in tiles:
        x = E + i * S
        y = N + j * S
        box = sh.box(x - 25, y - 25, x + S + 25, y + S + 25)
        ways = []
        for k in sorted(bins.query(box, predicate="intersects")):
            l, ty, w, b, lanes, key = lines[k]
            for part in parts(l.intersection(box), LineString):
                pts = [
                    c for a, d in part.coords for c in (round((a - x) * 100), round((d - y) * 100))
                ]
                ways.append(
                    [
                        ty,
                        w,
                        b,
                        lanes,
                        pts,
                        zlib.crc32(key.encode()),
                        round(l.project(Point(part.coords[0])), 2),
                        round(l.length, 2),
                    ]
                )
        wet = []
        for a in sorted(wt.query(box, predicate="intersects")):
            for poly in parts(water[a].intersection(box)):
                wet.append(
                    [
                        [
                            c
                            for px, py in r.coords
                            for c in (round((px - x) * 100), round((py - y) * 100))
                        ]
                        for r in [poly.exterior, *poly.interiors]
                    ]
                )
        local = [
            (round(a - x, 2), round(b - y, 2), k)
            for a, b, k in props
            if x <= a < x + S and y <= b < y + S
        ]
        idx = np.s_[j * 100 : j * 100 + 101, i * 100 : i * 100 + 101]
        z = zs[idx]
        dz = np.diff(z, axis=1, prepend=np.zeros((101, 1), dtype=int))
        assert abs(dz).max() < 32768
        name = f"{i}-{j}.bin"
        path = out / name
        sizes[name] = write(
            path,
            dict(
                i=i,
                j=j,
                z=dz.astype("<i2").tobytes(),
                cover=cover[idx].tobytes(),
                block=np.packbits(block[idx].ravel()).tobytes(),
                ways=ways,
                wet=wet,
                b=groups[i, j],
                points=local,
            ),
        )
        dig.update(path.read_bytes())
    # Read back the packaged heights before comparing every adjacent edge.
    edges = {}
    for name in sizes:
        r = msgpack.unpackb(gzip.decompress((out / name).read_bytes()))
        z = np.frombuffer(r["z"], "<i2").reshape(101, 101).cumsum(axis=1)
        edges[r["i"], r["j"]] = z
    for (i, j), z in edges.items():
        if (i + 1, j) in edges:
            seams += int((z[:, -1] != edges[i + 1, j][:, 0]).sum())
        if (i, j + 1) in edges:
            seams += int((z[-1] != edges[i, j + 1][0]).sum())
    far = C["horizon"]
    step = 100
    gx, gy = np.meshgrid(
        np.arange(E - far, E1 + far + 1, step), np.arange(N - far, N1 + far + 1, step)
    )
    z = T.load(CITY).heights(gx, gy)
    # Only consult neighbouring DTM files where the source tile has no valid values.
    for city in T.available():
        mask = ~np.isfinite(z)
        if city == CITY or not mask.any():
            continue
        meta = read(ROOT.parent / f"terrain/out/by_city/{city}.json")
        bounds = meta.get("bounds_e_n") or meta.get("extent_e_n")
        if not bounds or not sh.box(*bounds).intersects(REG.buffer(far)):
            continue
        z[mask] = T.load(city).heights(gx[mask], gy[mask])
    missing = int(np.isnan(z).sum())
    z = np.nan_to_num(z)
    z[far // step : (far + H) // step + 1, far // step : (far + W) // step + 1] = (
        zs[::20, ::20] / 20
    )
    size = write(
        out / "horizon.bin",
        dict(
            w=z.shape[1],
            h=z.shape[0],
            s=step,
            z=np.rint(z * 2).astype("<i2").tobytes(),
            map=cover[::2, ::2].tobytes(),
        ),
    )
    dig.update((out / "horizon.bin").read_bytes())
    views = cameras(lines, stats, tiles, pilot)
    manifest = {
        **{k: v for k, v in C.items() if k != "streetVersion"},
        "views": views,
        "tiles": tiles,
        "pilot": pilot,
        "center": INV.transform(E + W / 2, N + H / 2),
        "geoid": T.geoid_offset(E + W / 2, N + H / 2),
        "layers": {},
    }
    for k, src, date, conf in [
        ("terrain", "MOI DTM", "2003–2006", "derived"),
        ("surface", "WorldCover, OSM, Overture", "2021 / " + C["snapshot"], "derived"),
        ("roads", "OSM", C["snapshot"], "derived"),
        ("water", "OSM", C["snapshot"], "derived"),
        ("appearance", "daochu", C["snapshot"], "estimated"),
        ("trees", "WorldCover", "2021", "estimated"),
        ("fields", "WorldCover", "2021", "estimated"),
        ("street_objects", "OSM", C["snapshot"], "derived"),
    ]:
        manifest["layers"][k] = dict(
            source=src, source_date=date, confidence=conf, pending_survey=conf == "estimated"
        )
    save(out / "index.json", manifest)
    dig.update((out / "index.json").read_bytes())
    total = sum(sizes.values()) + size + (out / "index.json").stat().st_size
    elapsed = round(time.perf_counter() - start, 3)
    result = dict(
        seconds=elapsed,
        total=total,
        perKm2=total / (len(tiles) * 0.25),
        horizon=size,
        missingFar=missing,
        hash=dig.hexdigest(),
        unique=len(set(active)),
        duplicates=len(active) - len(set(active)),
        seams=seams,
        views=views,
        sizes=sizes,
    )
    save(WORK / ("pilot.json" if pilot else "build.json"), result)
    print(str(result)[:460])


if __name__ == "__main__":
    make("--pilot" in sys.argv, "--reuse" not in sys.argv)
