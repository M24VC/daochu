"""Build only regional data. All visible meshes are made at runtime."""

from common import *
from streetside import place
from dressing import assets, plan, make_yards
from lowland import scatter
from terraces import approaches, regrade
from grade import bench_sites, finished_grade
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
    # Give wide factory floors a narrow shoulder at the edge of their pad.
    # This samples the same level on both sides of walls between DTM nodes.
    banks = sh.STRtree(water)
    rim = burn([
        (p.buffer(2.2), 1) for p, _, ty, *_ in buildings
        if ty == "factory" and p.area >= 500 and banks.query(p, predicate="dwithin", distance=12).size
    ])
    wet = burn([(p, 1) for p in water]).astype(bool)
    cover[wet] = 80
    # Reduce steep banks inside wide water polygons, keeping upstream/downstream gradients.
    channel = gaussian_filter(minimum_filter(h, 7), 2.4) - 0.75
    bed = np.maximum(h - 3.5, channel)
    blend = gaussian_filter(wet.astype(float), 0.72)
    # Plan existing roadside furniture on the approach grade before local pad cuts.
    approach_z = np.rint((h * (1 - blend) + blend * bed) * 20).astype("<i4")
    # Do not drag a dry foundation down when smoothing an adjacent river bed.
    # The 5 m triangle crossing a bank may support a dry wall even if its
    # opposite vertex is wet. Taper the synthetic channel incision there.
    from scipy.ndimage import distance_transform_edt
    distance, nearest = distance_transform_edt(pad == 0, return_indices=True)
    blend *= np.clip((distance - 1.5) / 1.5, 0, 1)
    h = h * (1 - blend) + blend * bed
    edge = (rim > 0) & (pad == 0) & ~wet & ~road & (distance <= 1.5)
    h[edge] += np.clip(flat[tuple(nearest[:, edge])] - h[edge], -1.6, 1.6)
    tree_block = burn(
        [(p.buffer(2), 1) for p, *_ in buildings]
        + [(l.buffer(w / 2 + 2), 1) for l, k, w, *_ in lines]
        + [(p.buffer(2), 1) for p in water]
        + ([(zone, 1)] if not zone.is_empty else []),
        all_touched=True,
    )
    cover[(pad > 0) & ~wet] = 50
    heights = np.rint(h * 20).astype("<i4")
    return heights, cover, tree_block, approach_z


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
            shots.append(view(l, 0.5, [1.65, 18, 29][i], [-2, -16, -16][i]))
            v = view(choices[1 % len(choices)][1], 0.4, [18, 36, 40][i], [-19, -24, -25][i])
            v[2] += 32
            shots.append(v)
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


def mouths(water, lines, buildings, zone):
    from inventory import osm, num, excluded
    from collections import defaultdict
    from math import atan2

    wet = sh.STRtree(water)
    block = sh.STRtree(
        [p for p, *_ in buildings] + [l.buffer(w / 2 + 0.12) for l, k, w, b, *_ in lines if not b]
    )
    result = defaultdict(list)
    used = set()
    for key, t, g in osm("water"):
        if (
            not t.get("waterway")
            or excluded(t)
            or not (t.get("tunnel", "no") != "no" or t.get("covered") == "yes")
        ):
            continue
        for l in parts(g, LineString):
            for pts in [l.coords, list(l.coords)[::-1]]:
                x, y = pts[0]
                p = Point(x, y)
                if (
                    not REG.contains(p)
                    or zone.intersects(p)
                    or not len(wet.query(p, predicate="intersects"))
                ):
                    continue
                r = min(
                    3.0,
                    num(t.get("width"))
                    or {"river": 16, "stream": 3, "canal": 2}.get(t.get("waterway"), 0.8),
                )
                if (x, y) in used:
                    continue
                q = LineString(pts).interpolate(1)
                angle = atan2(q.y - y, q.x - x)
                dx, dy = math.cos(angle), math.sin(angle)
                # Fit the full lintel and both wing walls. A road close to the mouth
                # can require setting the concrete lip back into the mapped channel.
                # A narrower grate is preferable to a wing wall over the travel lane.
                slots = [
                    (size, d)
                    for size in (r, r * 0.72, max(0.3, r * 0.43))
                    for d in (0, 0.4, 0.8, 1.2, 1.6, 2.0, 2.5)
                ]
                for r, offset in slots:
                    a, b = x - offset * dx, y - offset * dy
                    if not REG.contains(Point(a, b)) or not len(
                        wet.query(Point(a, b), predicate="intersects")
                    ):
                        continue
                    hull = sh.Polygon(
                        [
                            (a + u * dx - v * dy, b + u * dy + v * dx)
                            for u, v in [
                                (-1.51, -r - 0.31),
                                (-1.51, r + 0.31),
                                (1.09, r + 0.31),
                                (1.09, -r - 0.31),
                            ]
                        ]
                    )
                    if zone.intersects(hull) or len(block.query(hull, predicate="intersects")):
                        continue
                    i, j = int((a - E) // S), int((b - N) // S)
                    result[i, j].append(
                        [
                            round(a - E - i * S, 2),
                            round(b - N - j * S, 2),
                            round(angle, 5),
                            round(r, 2),
                        ]
                    )
                    used.add((x, y))
                    break
                else:
                    # At very narrow roadside drains use a flush intake, never an obstruction.
                    for offset in (0, 0.5, 1.0, 1.5, 2.0):
                        a, b = x - offset * dx, y - offset * dy
                        center = Point(a, b)
                        disc = center.buffer(0.56)
                        if (
                            not REG.contains(center)
                            or zone.intersects(disc)
                            or len(block.query(disc, predicate="intersects"))
                            or not len(wet.query(center, predicate="intersects"))
                        ):
                            continue
                        i, j = int((a - E) // S), int((b - N) // S)
                        result[i, j].append(
                            [round(a - E - i * S, 2), round(b - N - j * S, 2), round(angle, 5), 0]
                        )
                        used.add((x, y))
                        break
    return result


def make(pilot=False, refresh=True):
    start = time.perf_counter()
    if refresh:
        collect()
    with open(PREPARED, "rb") as f:
        buildings, lines, land, water, props, zone, stats = pickle.load(f)
    measured = [r for r in buildings if r[6] != "estimated"]
    zs, cover, block, approach_z = ground(measured, lines, land, water, zone)
    tiles = (
        [t[:2] for t in stats["pilots"]]
        if pilot
        else [[i, j] for j in range(H // S) for i in range(W // S)]
    )
    out = OUT / ("pilot" if pilot else "region")
    out.mkdir(exist_ok=True)
    assets()
    props_by_tile, junctions = plan(buildings, lines, water, zone, props, cover, approach_z, tiles)
    zs = bench_sites(zs, measured, lines, water, props_by_tile, (E, N), S)
    zs = regrade(zs, measured, lines, water, zone)
    from infill import supported, screening
    from underpasses import profiles, facilities
    surface_lines = lines.copy()
    passages, corridors, flows = profiles(zone,zs,surface_lines)
    reject=screening(buildings,lines,land,list(facilities()),corridors)
    restricted=sh.union_all([zone,*corridors])
    from collections import Counter
    stable = [r for r in buildings if supported(r,zs)]
    accepted = [r for r in stable if reject(r) is None]
    stats['review_rejected'] = len(stable)-len(accepted)
    if len(accepted) != len(buildings):
        stats["slope_rejected"] = len(buildings) - len(stable)
        buildings = accepted
        stats.update(heights=dict(Counter(b[6] for b in buildings)), types=dict(Counter(b[2] for b in buildings)),
                     sources=dict(Counter(b[1].split("-")[2] for b in buildings)),
                     arcades=sum("arcade" in b[8] for b in buildings))
        selected = {b[1] for b in buildings}
        save(WORK / "heights.json", [r for r in read(WORK / "heights.json") if r["key"] in selected])
        save(WORK / "inventory.json", stats)
        with PREPARED.open("wb") as f:
            pickle.dump((buildings, lines, land, water, props, zone, stats), f)
    from plazas import plazas
    paved, islands = plazas(surface_lines,land,buildings,restricted)
    furnishing_zone = sh.union_all([restricted,*islands])
    from roadside_sources import sources
    # Reserve mapped spaces, boarding areas, entrances and sign anchors before
    # estimated street furniture competes for the same kerb frontage.
    reserved=[]
    for tags,g in sources(zone):
        if tags.get('amenity')=='parking_space':reserved.append(g)
        elif tags.get('highway')=='bus_stop':reserved.append(g.buffer(12))
        elif tags.get('barrier') in ('gate','lift_gate') or tags.get('amenity')=='parking_entrance':
            reserved.append(g.buffer(3.5))
        elif tags.get('advertising'):reserved.append(g.buffer(.9))
    keep_clear=sh.union_all([furnishing_zone,*reserved])
    props_by_tile, junctions = plan(buildings, lines, water, keep_clear, props, cover, approach_z, tiles)
    yards = make_yards(buildings, cover, lines, land, water)
    culverts = mouths(water, lines, buildings, zone)
    groups = {(i, j): [] for i, j in tiles}
    bins = sh.STRtree([l[0] for l in surface_lines])
    active = []
    for p, ident, ty, h, lv, seed, how, shared, features in buildings:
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
        options = dict(features)
        if "ground" in options:
            options["ground"] = [
                [
                    c
                    for a, b in ring
                    for c in (round((a - E - i * S) * 100), round((b - N - j * S) * 100))
                ]
                for ring in features["ground"]
            ]
        if "piers" in options:
            options["piers"] = [
                [round(a - E - i * S, 2), round(b - N - j * S, 2)] for a, b in features["piers"]
            ]
        if "fronts" in options:
            ring = list(p.exterior.coords)
            options["fronts"] = [
                [a, round(math.dist(ring[a], ring[a + 1]) / RULES["bayTarget"])]
                for a in options["fronts"]
            ]
            assert all(
                RULES["bayMin"] <= math.dist(ring[a], ring[a + 1]) / num <= RULES["bayMax"]
                for a, num in options["fronts"]
            )
        level = (
            int(zs[round((y - N) / 5), round((x - E) / 5)])
            if "deck" in options
            else finished_grade(zs, options.get("ground", rings), i * S, j * S)
        )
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
                level,
                options,
            ]
        )
        active.append(ident)
    accesses = approaches(buildings, lines, water, restricted, props_by_tile, zs, groups)
    roots = scatter(buildings, lines, water, restricted, props_by_tile, cover, zs, yards, accesses, paved, islands)
    placed = place(groups, lines, water, keep_clear, props_by_tile, junctions, accesses, roots, props, zs, yards)
    from roadside import layout
    equipment = layout(groups,surface_lines,water,furnishing_zone,props_by_tile,junctions,accesses,
                       roots,props,zs,placed,land,flows)
    elevated = [p.buffer(0.02) for p, *_, features in buildings if "deck" in features]
    embedded = {
        k
        for k, (l, ty, w, b, lanes, key) in enumerate(lines)
        if b and ty in ("footway", "path", "steps") and any(p.covers(l) for p in elevated)
    }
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
            l, ty, w, b, lanes, key = surface_lines[k]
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
                        *([True] if k in embedded else []),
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
                paving=[[encode(p.exterior)]+[encode(r) for r in p.interiors] for p in paved if p.intersects(box)],
                islands=[encode(p.exterior) for p in islands if p.intersects(box)],
                oneWay={str(r[5]):flows[r[5]] for r in ways if flows.get(r[5])},
                passages=[rec for hull,rec in passages if hull.intersects(box)],
                wet=wet,
                b=groups[i, j],
                points=local,
                yard=yards[j * 250 : j * 250 + 251, i * 250 : i * 250 + 251].tobytes(),
                plants=roots[i, j],
                approaches=accesses[i, j],
                decor=props_by_tile[i, j],
                joins=junctions[i, j],
                mouths=culverts[i, j],
                streetKit=placed[i, j],
                **equipment[i,j],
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
        "height_sources": stats["heights"],
        "height_reference": {
            "wsf_area": "WSF 3D V02 / 90 m",
            "ghs_area": "GHS-BUILT-H 2018 / 100 m",
        },
        "detail_version": C.get("streetVersion"),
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
        ("banks", "OSM river without width / building setbacks", C["snapshot"], "estimated"),
        ("water", "OSM", C["snapshot"], "derived"),
        ("passages", "OSM tunnel/layer + estimated depth and portals", C["snapshot"], "estimated"),
        ("markings", "OSM oneway, lanes, width and road class", C["snapshot"], "estimated"),
        ("infill", "roads, neighbouring buildings and land cover", C["snapshot"], "estimated"),
        ("arcade", "frontage and road clearance", C["snapshot"], "estimated"),
        ("islands", "OSM lane insets, kerbs and planting", C["snapshot"], "estimated"),
        ("parking", "OSM and Overture parking areas, terminal aprons", C["snapshot"], "estimated"),
        ("appearance", "daochu", C["snapshot"], "estimated"),
        ("frontage", "OSM / Overture / land use", C["snapshot"], "estimated"),
        ("clearance", "OSM", C["snapshot"], "estimated"),
        ("trees", "WorldCover, DTM, roads, water / lowland.json", "2026-12-28", "estimated"),
        ("plants", "lowland.json / seeded lowland root samples", "2026-12-28", "estimated"),
        ("fields", "WorldCover", "2021", "estimated"),
        ("street_objects", "OSM", C["snapshot"], "derived"),
        ("decor", "props + road class, setbacks and cover", C["snapshot"], "estimated"),
        ("yard", "land use, field edges, buildings and roads", C["snapshot"], "estimated"),
        ("joins", "shared OSM nodes", C["snapshot"], "estimated"),
        ("approaches", "DTM, facade and road clearance", C["snapshot"], "estimated"),
        ("foundation", "terrain and footprint perimeter", C["snapshot"], "estimated"),
        ("streetKit", "M24VC streetside / setbacks", "2026-12-29", "estimated"),
        ("roadside", "OSM, roadside clearances and building use", C["snapshot"], "estimated"),
        ("bays", "OSM spaces and parking polygons, Overture infrastructure", C["snapshot"], "estimated"),
        ("controls", "OSM traffic signals and intersection geometry", C["snapshot"], "estimated"),
        ("cables", "estimated pole attachments", C["snapshot"], "estimated"),
        ("halls", "OSM raised station outlines, tracks and entrances", C["snapshot"], "estimated"),
        ("mouths", "OSM waterway tunnel endpoints", C["snapshot"], "estimated"),
    ]:
        manifest["layers"][k] = dict(
            source=src, source_date=date, confidence=conf, pending_survey=conf == "estimated"
        )
    from settlements import sites
    if sites() is not None:
        city = next(t["name"] for t in read(ROOT.parent / "config/cities.json") if t["id"]==CITY)
        manifest["layers"]["infill"]["context"] = (
            f"{city}政府門牌點位統計，依政府資料開放授權條款第1版利用之衍生物。"
            f"https://data.gov.tw/license • OpenAddresses / Overture {C['release']} "
            "https://docs.overturemaps.org/attribution/#taiwan"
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
