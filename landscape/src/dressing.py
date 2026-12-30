"""Shared CC0 finishes + measured-clearance sampling for estimated streetscape layers."""

from common import *
from collections import Counter, defaultdict
from PIL import Image
from scipy.ndimage import distance_transform_edt, gaussian_filter
from shapely import Point, LineString, Polygon
from rasterio.features import rasterize
from affine import Affine
import math, zlib

# The cell order is part of the contract with web/materials.ts.
FINISHES = [
    "asphalt_scan",
    "concrete_scan",
    "tw_red_sidewalk_brick",
    "grass_mix",
    "dirt_scan",
    "gravel_scan",
    "curb_stone_scan",
    "tw_asphalt_patch",
    "tw_erding_gwa_tile",
    "tw_washed_pebble",
    "tw_cement_plaster_wall",
    "tw_mosaic_beige",
    "tw_mosaic_teal",
    "tw_corrugated_cream",
    "tw_corrugated_blue",
    "tw_roof_waterproof",
]
MODELS = [
    "streetlight",
    "utility_pole",
    "sedan_compact",
    "batch2_suv_crossover",
    "batch2_scooter_commuter",
    "batch2_scooter_mini",
    "lowland_street_a",
    "lowland_street_b",
    None,
    None,
    None,
    "batch2_van_micro",
]


def assets():
    folder = OUT / "shared"
    folder.mkdir(exist_ok=True)
    for p in (ROOT / "sample/shared").iterdir():
        shutil.copyfile(p, folder / p.name)


def make_yards(buildings, cover, lines, land, water):
    """Global 2 m surface samples, clipped only after classification.

    Keep the existing byte grid. Low nibble = ground use, high nibble =
    smoothed field coverage for interpolating an embankment on both sides of a seam.
    """
    shape = (H // 2 + 1, W // 2 + 1)
    tf = Affine(2, 0, E - 1, 0, 2, N - 1)

    def paint(items):
        return (
            rasterize(items, out_shape=shape, transform=tf, dtype="uint8")
            if items
            else np.zeros(shape, np.uint8)
        )

    def land_use(*types):
        return paint([(p, 1) for k, p in land if k in types]).astype(bool)

    def distance(mask):
        return (
            distance_transform_edt(mask == 0).astype("f") * 2
            if mask.any()
            else np.full(shape, 1e4, "f")
        )

    # Retain mapped open land even where WorldCover says built-up. A school
    # parcel may have both a lawn and a paved apron immediately around its buildings.
    preserve = land_use(
        "park", "school", "pitch", "playground", "dog_park", "flowerbed", "kindergarten"
    )
    shore = paint([(p.buffer(5), 1) for p in water]).astype(bool)
    factory = land_use("industrial", "garages", "construction")
    lots = land_use("residential", "plaza", "pedestrian", "religious", "farmyard")
    farmland = land_use("farmland", "orchard")
    width = paint(
        [
            (l.buffer(w / 2), 1)
            for l, k, w, b, *_ in lines
            if not b
            and w >= 2.5
            and k not in ("rail", "path", "track", "footway", "cycleway", "steps")
        ]
    )
    road = distance(width)
    footprint = paint([(p, 2 if ty in ("factory", "public") else 1) for p, _, ty, *_ in buildings])
    walls = paint([(Polygon(hole), 1) for p, *_ in buildings for hole in p.interiors])
    dist = distance(footprint)
    kind = cover[
        np.ix_(
            np.rint(np.arange(shape[0]) * 0.4).astype(int),
            np.rint(np.arange(shape[1]) * 0.4).astype(int),
        )
    ]
    built = (kind == 50) | lots | factory
    # Use the surrounding block rather than the colour of a single 10 m cell.
    density = gaussian_filter(built.astype("f"), 7)
    crop = farmland | (np.isin(kind, [40, 42]) & ~factory & ~lots & (density < 0.68))
    crop &= ~(preserve | shore | (kind == 80))
    urban = (built | (density > 0.46) | ((road < 17) & (dist < 19))) & ~crop
    urban &= ~np.isin(kind, [10, 80]) & ~preserve & ~shore
    surface = np.zeros(shape, np.uint8)
    # 1 walk, 2 concrete, 3 aggregate, 4 weeds, 5 loading, 6 asphalt,
    # 7 vegetable beds, 8 protected green, 9 courtyard. No new walls inferred.
    surface[urban] = 3
    surface[urban & (dist > 16) & (road > 9)] = 4
    surface[urban & (dist > 15) & (road > 9) & (density < 0.68)] = 7
    surface[urban & ((road < 9) | (dist <= 9))] = 2
    surface[urban & (road <= 10) & (dist > 8) & (density > 0.45)] = 6
    surface[urban & factory] = 5
    surface[urban & factory & (dist > 14)] = 3
    surface[urban & (walls > 0)] = 9
    surface[urban & (dist <= 4)] = 1
    surface[urban & (road <= 3) & (dist > 4)] = 2
    surface[(preserve | shore) & ~np.isin(kind, [10, 80])] = 8
    surface[(footprint > 0) & (kind != 80)] = 1
    # A row's forecourt is a continuous strip from its actual front to the
    # nearest parallel road. Allow it to cross a noisy cover classification.
    roads = [
        (l, w)
        for l, k, w, b, *_ in lines
        if not b and w >= 2.5 and k not in ("rail", "track", "path", "footway")
    ]
    net = sh.STRtree([l for l, w in roads])
    walks = []
    for poly, _, ty, _, _, _, _, shared, features in buildings:
        if ty != "town" or not roads:
            continue
        pts = poly.exterior.coords
        for i, (a, b) in enumerate(zip(pts, pts[1:])):
            length = math.dist(a, b)
            if length < 3 or i in shared:
                continue
            mid = Point((a[0] + b[0]) / 2, (a[1] + b[1]) / 2)
            if not net.query(mid, predicate="dwithin", distance=19).size:
                continue
            line, w = roads[net.nearest(mid)]
            if mid.distance(line) > w / 2 + (16 if i in features.get("fronts", []) else 9):
                continue
            u, v = [line.interpolate(line.project(Point(pt))) for pt in (a, b)]
            if (
                u.distance(v) < length * 0.72
                or max(Point(a).distance(u), Point(b).distance(v)) > w / 2 + 17
            ):
                continue
            strip = Polygon([a, b, v.coords[0], u.coords[0]])
            if strip.is_valid and strip.area > 1:
                walks.append((strip.buffer(0.6), 1))
    walk = (paint(walks) > 0) & ~preserve & ~shore & ~farmland
    surface[walk] = 1
    crop &= ~walk & (dist > 2)
    field = gaussian_filter(crop.astype("f"), 1.85)
    # Low-pass only the land classification. Do not filter imagery or road masks.
    field[walk | (footprint != 0) | (kind == 80)] = 0
    parking = paint([(p.buffer(-1.45), 1) for k,p in land if k=="parking" and not p.buffer(-1.45).is_empty]) > 0
    parking &= ~preserve & ~shore & (footprint == 0)
    surface[parking] = 10
    field[parking] = 0
    return surface | (np.rint(field * 15).astype(np.uint8) << 4)


def plan(buildings, lines, water, zone, props, cover, z, tiles):
    active = set(map(tuple, tiles))
    objects = defaultdict(list)
    joins = defaultdict(list)
    counts = Counter()
    footprints = [p for p, *_ in buildings]
    houses = sh.STRtree(footprints)
    network = [
        (l, k, w, key)
        for l, k, w, b, lanes, key in lines
        if not b
        and k
        not in (
            "rail",
            "steps",
            "cycleway",
            "footway",
            "path",
            "track",
            "motorway",
            "trunk",
            "pedestrian",
        )
        and w >= 2.55
    ]
    roads = sh.STRtree([l for l, *_ in network])
    blocked = [
        l.buffer(w / 2 + 0.18, quad_segs=3) for l, k, w, b, *_ in lines if not b or k == "rail"
    ]
    blocked += water + [zone] + [Point(x, y).buffer(5) for x, y, k in props]
    # Also honour mapped building entrances from the same regional source, if present.
    import osmium as osm

    ep = PRIVATE / "doors.json"
    if not ep.exists():
        door_points = []
        for pt in osm.FileProcessor(
            os.path.relpath(ROOT.parent / "data/osm_taiwan" / C["osm"]), osm.osm.NODE
        ).with_filter(osm.filter.KeyFilter("entrance")):
            if (
                BBOX[0] <= pt.lon <= BBOX[2]
                and BBOX[1] <= pt.lat <= BBOX[3]
                and pt.tags.get("entrance") != "no"
            ):
                door_points.append(FWD.transform(pt.lon, pt.lat))
        save(ep, door_points)
    mapped_doors = read(ep)
    blocked.extend(Point(*xy).buffer(2.2) for xy in mapped_doors)
    counts["mapped_entrances"] = len(mapped_doors)
    # Keep the entire facade setback free. Reserve access corridors from each likely entrance to its nearest curb.
    entrances = []
    for p, ident, ty, h, lv, seed, how, shared, opts in buildings:
        if ty in ("tank",):
            continue
        xy = list(p.exterior.coords)
        for edge, (a, b) in enumerate(zip(xy, xy[1:])):
            length = math.dist(a, b)
            if length < 2.4 or edge in shared:
                continue
            half = Point((a[0] + b[0]) / 2, (a[1] + b[1]) / 2)
            if not len(roads):
                continue
            n = roads.nearest(half)
            l, k, w, key = network[n]
            proj = l.interpolate(l.project(half))
            if (
                half.distance(proj) > w / 2 + 14
                or (proj.x - half.x) * (b[1] - a[1]) * (1 if p.exterior.is_ccw else -1)
                - (proj.y - half.y) * (b[0] - a[0]) * (1 if p.exterior.is_ccw else -1)
                < 0
            ):
                continue
            steps = (
                round(length / 5) if edge in opts.get("fronts", []) else max(1, round(length / 8))
            )
            for j in range(steps):
                t = (j + 0.5) / steps
                pt = Point(a[0] * (1 - t) + b[0] * t, a[1] * (1 - t) + b[1] * t)
                end = l.interpolate(l.project(pt))
                entrances.append(LineString([pt, end]).buffer(0.88, cap_style=2))
    obstacle = sh.STRtree(blocked + entrances + [p.buffer(1.15, quad_segs=2) for p in footprints])
    poles = defaultdict(list)
    occupied = defaultdict(list)
    # Nodes shared by distinct roads. Require a crossing angle to reject simple way splits.
    nodes = defaultdict(list)
    for l, k, w, key in network:
        for a, b in l.coords:
            nodes[(round(a, 2), round(b, 2))].append((l, k, w, key))
    marked = defaultdict(list)
    for (x, y), items in nodes.items():
        if len(items) < 2 or max(r[2] for r in items) < 5.6:
            continue
        axes = []
        for l, k, w, key in items:
            s = l.project(Point(x, y))
            a = l.interpolate(max(0, s - 4))
            b = l.interpolate(min(l.length, s + 4))
            theta = math.atan2(b.y - a.y, b.x - a.x)
            axes.append(theta)
        if max(abs(math.sin(theta - axes[0])) for theta in axes) < 0.48:
            continue
        # A bend between two ways is not an intersection. Ignore driveways and
        # minor service spurs, including the short links between separated lanes.
        arms = []
        for l, k, w, key in items:
            if k == "service" or w < 3.5:
                continue
            s = l.project(Point(x, y))
            for side in (-1, 1):
                if not 0 <= s + side * 3 <= l.length:
                    continue
                tip = l.interpolate(s + side * 3)
                az = math.atan2(tip.y - y, tip.x - x)
                if all(math.cos(az - u) < 0.91 for u in arms):
                    arms.append(az)
        if len(arms) < 3:
            continue
        for (l, k, w, key), theta in zip(items, axes):
            if w < 5.5 or k == "service":
                continue
            span = max(
                (
                    other[2]
                    for other, az in zip(items, axes)
                    if other[1] != "service" and abs(math.sin(theta - az)) > 0.6
                ),
                default=0,
            )
            if span < 3.5:
                continue
            s = l.project(Point(x, y))
            reach = span / 2 + 1.9
            for side in (-1, 1):
                if not 1 < s + side * (reach + 2) < l.length - 1:
                    continue
                q = l.interpolate(s + side * reach)
                r = l.interpolate(s + side * (reach + 1))
                # Separate carriageways need a single crossing over both. Suppress
                # partial stripes on one lane when its parallel neighbour is adjacent.
                if any(
                    j != key
                    and abs(math.sin(theta - az)) > 0.6
                    and k2 != "service"
                    and abs(l2.project(Point(x, y)) - l2.project(q)) > 1.7
                    for (l2, k2, w2, j), az in zip(items, axes)
                ):
                    continue
                parallel = False
                for idx in roads.query(q, predicate="dwithin", distance=w + 2):
                    ll, kk, ww, j = network[idx]
                    if j == key or ww < 4 or kk == "service":
                        continue
                    u = ll.project(q)
                    pa, pb = ll.interpolate(max(0, u - 1)), ll.interpolate(min(u + 1, ll.length))
                    if (
                        abs(math.sin(math.atan2(pb.y - pa.y, pb.x - pa.x) - theta)) < 0.32
                        and q.distance(ll) < (w + ww) / 2 + 1.6
                    ):
                        parallel = True
                        break
                if parallel:
                    continue
                a, b = q.coords[0]
                i, j = int((a - E) // S), int((b - N) // S)
                if (i, j) not in active:
                    continue
                cell = int(a // 16), int(b // 16)
                if any(
                    q.distance(prior) < 9
                    for k1 in range(cell[0] - 1, cell[0] + 2)
                    for k2 in range(cell[1] - 1, cell[1] + 2)
                    for prior in marked[k1, k2]
                ):
                    continue
                marked[cell].append(q)
                joins[i, j].append(
                    [
                        round(a - E - i * S, 2),
                        round(b - N - j * S, 2),
                        round(math.atan2(r.y - b, r.x - a), 5),
                        w,
                    ]
                )
                counts["crosswalk"] += 1
    junctions = sh.STRtree([Point(pt) for pt, items in nodes.items() if len(items) > 1])
    # One globally ordered candidate stream. Check the actual oriented parking envelope, never just its centre.
    for l, k, w, key in network:
        if l.length < 9:
            continue
        seed = zlib.crc32(key.encode())
        spacing = 8 if w >= 4.2 else 12
        for n, d in enumerate(np.arange(4 + seed % 6, l.length - 3, spacing)):
            q = l.interpolate(d)
            x, y = q.coords[0]
            i, j = int((x - E) // S), int((y - N) // S)
            if (i, j) not in active:
                continue
            if len(junctions.query(q, predicate="dwithin", distance=6.5)):
                continue
            a = l.interpolate(d - 2)
            b = l.interpolate(d + 2)
            angle = math.atan2(b.y - a.y, b.x - a.x)
            dx, dy = math.cos(angle), math.sin(angle)
            for side in (-1, 1):
                val = zlib.crc32(f"{key}/{n}/{side}".encode())
                roll = val % 100
                # 0 lamp, 1 pole, 2/3/11 cars, 4/5 scooters, 6/7 street trees, 12 pots, 13 shrubs.
                if w >= 4 and (n + side + seed) % 5 == 0:
                    typ = 0 if side > 0 else 1
                elif roll < 23 and w >= 4.2:
                    typ = [2, 3, 11][val // 100 % 3]
                elif roll < 46:
                    typ = 4 + val // 100 % 2
                elif roll < 76:
                    typ = 6 + int((val // 100) % 1000 < C["planting"]["flowerFraction"] * 1000)
                elif roll < 94:
                    typ = 12
                else:
                    typ = 13
                if k == "service" and w < 3 and roll >= 62:
                    continue
                car = typ in (2, 3, 11)
                scooter = typ in (4, 5)
                tree = typ in (6, 7)
                L, D = (
                    (5.45, 2.42)
                    if car
                    else (
                        (2.23, 1.05)
                        if scooter
                        else (
                            (1.24, 1.24)
                            if tree
                            else (0.85, 0.85) if typ in (12, 13) else (0.58, 0.58)
                        )
                    )
                )
                offset = w * 0.5 + D * 0.5 + (0.55 if not tree else 1.0)
                cx = round(x - dy * side * offset, 2)
                cy = round(y + dx * side * offset, 2)
                if not (E <= cx < E1 and N <= cy < N1):
                    continue
                u, v = round((cx - E) / 5), round((cy - N) / 5)
                c = cover[v, u]
                if c == 80:
                    continue
                urban = (
                    c == 50
                    or len(houses.query(Point(cx, cy), predicate="dwithin", distance=17)) > 0
                )
                if not urban and (typ not in (1, 6, 7, 13) or roll % 4 or c in (40, 42, 10)):
                    continue
                poly = Polygon(
                    [
                        (cx + dx * r - dy * s, cy + dy * r + dx * s)
                        for r, s in [
                            (-L / 2, -D / 2),
                            (L / 2, -D / 2),
                            (L / 2, D / 2),
                            (-L / 2, D / 2),
                        ]
                    ]
                )
                if len(obstacle.query(poly, predicate="intersects")):
                    continue
                if tree and len(houses.query(poly, predicate="dwithin", distance=2.2)):
                    continue
                if np.ptp(z[max(0, v - 1) : v + 2, max(0, u - 1) : u + 2]) > 14:
                    continue
                cell = (int(cx // 8), int(cy // 8))
                neighbors = [
                    val
                    for ex in range(cell[0] - 1, cell[0] + 2)
                    for ey in range(cell[1] - 1, cell[1] + 2)
                    for val in occupied[ex, ey]
                ]
                if any(poly.distance(t) < 0.42 for t in neighbors):
                    continue
                I, J = int((cx - E) // S), int((cy - N) // S)
                if (I, J) not in active:
                    continue
                occupied[cell].append(poly)
                turn = angle + (math.pi if side < 0 else 0)
                if typ == 0:
                    turn = angle - side * math.pi / 2
                entry = [
                    typ,
                    round(cx - E - I * S, 2),
                    round(cy - N - J * S, 2),
                    round(turn, 5),
                    int(val % 251),
                ]
                objects[I, J].append(entry)
                counts[(MODELS + ["pot", "hedge"])[typ]] += 1
                if typ == 1:
                    poles[key, side].append((cx, cy, entry))
    save(PRIVATE / "entry-access.json", [sh.to_geojson(g) for g in entrances])
    for row in poles.values():
        for (x, y, item), (a, b, _) in zip(row, row[1:]):
            length = math.hypot(a - x, b - y)
            if not 12 < length < 68:
                continue
            if len(
                houses.query(LineString([(x, y), (a, b)]), predicate="dwithin", distance=1.2)
            ) or zone.intersects(LineString([(x, y), (a, b)])):
                continue
            item.extend(
                [
                    round(a - x, 2),
                    round(b - y, 2),
                    round(
                        (
                            int(z[round((b - N) / 5), round((a - E) / 5)])
                            - int(z[round((y - N) / 5), round((x - E) / 5)])
                        )
                        * 0.05,
                        2,
                    ),
                ]
            )
            counts["wire_spans"] += 1
    save(WORK / ("dress-pilot.json" if len(active) == 3 else "dress.json"), dict(counts))
    return objects, joins


if __name__ == "__main__":
    assets()
