"""Seeded attached housing estimates in gaps along built-up streets."""

import math
import zlib
from collections import defaultdict
from affine import Affine
from rasterio.features import shapes
from scipy.ndimage import gaussian_filter
from settlements import sites
import shapely as sh
from shapely.geometry import shape, Polygon, Point
import numpy as np
from common import E, N, W, H, REG, C, RULES

STREETS = {"primary", "secondary", "tertiary", "residential", "unclassified", "living_street", "service"}


def exclusions(lines, land, water, zone, cover):
    # Work in projected metres. Keep the full WorldCover cells, not just their centres.
    cover_mask = (cover != 50).astype("u1")
    raster = [
        shape(p) for p, v in shapes(cover_mask, mask=cover_mask, transform=Affine(10, 0, E, 0, 10, N))
    ]
    plots = [p for k, p in land if k not in ("residential", "commercial", "retail")]
    routes = [l.buffer(w / 2 + 0.12, quad_segs=10) for l, k, w, *_ in lines]
    return routes + plots + water + [zone] + raster


def cut_overhangs(buildings, lines):
    # A roof polygon can extend over both lanes of a through road. Keep service
    # passages, stations and bridges, and trim only the conflicting street side.
    corridors = sh.STRtree(
        [
            l.buffer(w / 2 + (2.25 if w >= 6 else 1.15), quad_segs=3)
            for l, k, w, bridge, *_ in lines
            if not bridge and k in STREETS - {"service"}
        ]
    )
    changed = 0
    for i, (p, key, ty, h, lv, seed, how, shared, opt) in enumerate(buildings):
        if ty != "town" or "ground" not in opt:
            continue
        hits = corridors.query(p, predicate="intersects")
        if not len(hits):
            continue
        q = sh.set_precision(p.difference(sh.union_all(corridors.geometries.take(hits))), 0.01)
        q = max(
            (v for v in sh.get_parts(q) if v.geom_type == "Polygon"), key=lambda v: v.area, default=None
        )
        if q is None or q.area < max(18, p.area * 0.45):
            continue
        q = q.simplify(0.025)
        # Preserve the previous ground recess wherever a service passage remains.
        parts = []
        j = 0
        for n in opt["islands"]:
            piece = Polygon(opt["ground"][j], opt["ground"][j + 1 : j + n])
            j += n
            parts.extend(
                r
                for r in sh.get_parts(sh.set_precision(q.intersection(piece), 0.01))
                if r.geom_type == "Polygon" and r.area >= 1
            )
        if not parts:
            continue
        config = {"setback": True}
        if q.area - sum(r.area for r in parts) > 0.00001:
            config.update(ground_options(parts, opt["clear"]))
        buildings[i] = (q, key, ty, h, lv, seed, how, [], config)
        changed += 1
    return changed


def ground_options(parts, clearance):
    return dict(
        ground=[list(r.coords)[:-1] for p in parts for r in [p.exterior, *p.interiors]],
        islands=[1 + len(p.interiors) for p in parts],
        clear=clearance,
    )


def rows(buildings, lines, land, water, zone, cover, road_tags):
    streets = [
        r
        for r in lines
        if r[1] in STREETS
        and not r[3]
        and road_tags.get(r[5], {}).get("service")
        not in ("parking_aisle", "driveway", "drive-through", "emergency_access")
    ]
    streets.sort(key=lambda r: (r[1] == "service", -r[2], r[5]))
    den = gaussian_filter((cover == 50).astype("f"), 4)
    mask = sites()
    existing = [r[0] for r in buildings]
    bt = sh.STRtree(existing)
    constraints = exclusions(lines, land, water, zone, cover)
    blocked = sh.STRtree(constraints + [p.buffer(0.17, join_style=2) for p in existing])
    # Estimate the smallest street-facing footprint that accommodates a local
    # cluster. Restrict side and rear growth when nearby lots have no support.
    road_fence = sh.STRtree(
        [l.buffer(w / 2 + (0.7 if k == "service" else 1.15), quad_segs=3) for l, k, w, *_ in streets]
    )
    sh.prepare(blocked.geometries)
    occupied = defaultdict(list)
    added = []

    def cells(p):
        x, y, u, v = p.bounds
        for i in range(int(x // 32), int(u // 32) + 1):
            for j in range(int(y // 32), int(v // 32) + 1):
                yield (i, j)

    def parcel(strip, axis, normal, seed, bay, lv, town, inside):
        # On dense blocks a door can sit on the outside edge of the arcade.
        tolerance = 2.35 if town > 0.86 else 1.65
        if mask is not None and not mask.query(strip, predicate="dwithin", distance=tolerance).size:
            return
        hits = blocked.query(strip, predicate="intersects")
        obstacles = [blocked.geometries[m] for m in sorted(hits)]
        obstacles.extend(road_fence.geometries.take(road_fence.query(strip, predicate="intersects")))
        for cell in cells(strip):
            obstacles.extend(occupied.get(cell, ()))
        free = strip.intersection(REG)
        for obstacle in obstacles:
            if free.is_empty:
                return
            free = free.difference(obstacle)
        for part in sh.get_parts(free):
            if part.geom_type != "Polygon" or part.area < 34:
                continue
            pts = sh.get_coordinates(part.exterior)
            along = pts @ axis
            across = pts @ normal
            x0, x1 = along.min(), along.max()
            y0, y1 = across.min(), across.max()
            if mask is not None:
                indices = mask.query(part, predicate="dwithin", distance=tolerance)
                if not indices.size:
                    continue
                support = sh.get_coordinates(mask.geometries.take(indices))
                projection = support @ axis
                dep = support @ normal
                # A single address supports a narrow townhouse. Keep at least a
                # half bay on either side of the outermost occupied frontage.
                margin = bay * (1.43 if len(indices) > 1 else 1.08)
                x0 = max(x0, projection.min() - margin)
                x1 = min(x1, projection.max() + margin)
                y1 = min(y1, dep.max() + 13)
                y0 = max(y0, dep.min() - 13)
                if len(indices) == 1 and town < 0.63:
                    continue
                if min(x1 - x0, y1 - y0) < 3.5:
                    continue
                box = Polygon([axis * x + normal * y for x, y in ((x0, y0), (x1, y0), (x1, y1), (x0, y1))])
                part = part.intersection(box)
            elif town < 0.96 or len(bt.query(part, predicate="dwithin", distance=3)) < 2:
                continue
            trimmed = part.buffer(-1.7, join_style=2).buffer(1.66, join_style=2)
            for g in sh.get_parts(trimmed):
                if g.area < 35 or g.geom_type != "Polygon":
                    continue
                p = sh.set_precision(g.simplify(0.08), 0.01)
                if not isinstance(p, Polygon) or not p.is_valid or p.interiors:
                    continue
                if not free.covers(p):
                    p = sh.set_precision(g, 0.01)
                if not isinstance(p, Polygon) or p.interiors or not free.covers(p):
                    continue
                if (
                    mask is not None
                    and not mask.query(p, predicate="dwithin", distance=tolerance + 0.06).size
                ):
                    continue
                if p.area < 0.60 * p.minimum_rotated_rectangle.area:
                    continue
                pts = np.array(p.exterior.coords)
                lengths = np.linalg.norm(np.diff(pts, axis=0), axis=1)
                if min(lengths) < 0.06 or max(lengths) < 5 or p.minimum_clearance < 0.05:
                    continue
                if any(p.intersects(o) for cell in cells(p) for o in occupied.get(cell, ())):
                    continue
                code = zlib.crc32(p.wkb, seed)
                key = f'B-{C["code"]}-EST-{code:08x}-{seed:08x}'
                added.append(
                    (
                        p,
                        key,
                        "town",
                        round(lv * RULES["referenceLevel"], 2),
                        lv,
                        code,
                        "estimated",
                        [],
                        dict(bay=round(bay, 2), interior=inside),
                    )
                )
                block = p.buffer(0.13)
                for cell in cells(block):
                    occupied[cell].append(block)

    segments = []
    for line, kind, width, _, _, rid in streets:
        simple = line.simplify(0.85)
        for a, b in zip(simple.coords, list(simple.coords)[1:]):
            length = math.dist(a, b)
            if length < 4:
                continue
            dx, dy = (b[0] - a[0]) / length, (b[1] - a[1]) / length
            for side in [-1, 1]:

                def at(u, v):
                    return (a[0] + dx * u - side * dy * v, a[1] + dy * u + side * dx * v)

                setback = width / 2 + (1.05 if kind == "service" else 1.5)
                chunks = max(1, round(length / 25))
                for k in range(chunks):
                    left = k * length / chunks
                    right = (k + 1) * length / chunks
                    x, y = at((left + right) / 2, setback + 7)
                    i, j = int((x - E) // 10), int((y - N) // 10)
                    if not (0 <= i < W // 10 and 0 <= j < H // 10) or den[j, i] < 0.53:
                        continue
                    mid = Point(x, y)
                    if mask is not None and not mask.query(mid, predicate="dwithin", distance=23).size:
                        continue
                    ix = bt.query(mid, predicate="dwithin", distance=49)
                    neighbours = [n for n in ix if buildings[n][2] == "town" and existing[n].area > 25]
                    if len(neighbours) < 3:
                        continue
                    seed = zlib.crc32(f"{rid}/{a}/{side}/{k}".encode())
                    close = sorted(neighbours, key=lambda n: (mid.distance(existing[n]), n))[:9]
                    if mid.distance(existing[close[0]]) > 32:
                        continue
                    lv = max(2, min(6, round(float(np.median([buildings[n][4] for n in close])))))
                    spans = []
                    depths = []
                    for n in close:
                        g = existing[n].exterior
                        xx, yy = g.xy
                        along = np.ptp(np.asarray(xx) * dx + np.asarray(yy) * dy)
                        across = np.ptp(np.asarray(xx) * dy - np.asarray(yy) * dx)
                        if 6 < across < 32:
                            depths.append(across)
                        if 3.6 < along < 27:
                            spans.append(along / max(1, round(along / 5)))
                    bay = float(np.clip(np.median(spans), 4.2, 5.8)) if spans else 5
                    depth = np.clip(np.median(depths) if depths else 15, 17, 23)
                    if kind == "service":
                        depth *= 0.87
                    # Interrupt very long runs with an occasional break between lots.
                    end = right - (1.6 if seed % 5 == 0 else 0.05)
                    axis = np.array([dx, dy])
                    normal = np.array([-side * dy, side * dx])
                    for inner in [False, True]:
                        if inner and (mask is None or den[j, i] < 0.66):
                            continue
                        low = setback + (depth + 1.4 if inner else 0)
                        high = low + (16 if inner else depth)
                        strip = Polygon(
                            [at(u, v) for u, v in [(left, low), (end, low), (end, high), (left, high)]]
                        )
                        args = (strip, axis, normal, seed, bay, lv, den[j, i], inner)
                        if inner:
                            segments.append(args)
                        else:
                            parcel(*args)
    for args in segments:
        parcel(*args)
    added.extend(back_lots(buildings + added, lines, land, water, zone, cover))
    return added


# Courtyards and inner lanes without an explicit road segment. Support must
# come from occupied neighbourhood cells that no frontage has accounted for.
def back_lots(buildings, lines, land, water, zone, cover):
    cells = sites()
    if cells is None or not buildings:
        return []
    blocks = [r[0] for r in buildings]
    tree = sh.STRtree(blocks)
    street = [l for l, k, w, b, *_ in lines if k in STREETS and not b]
    if not street:
        return []
    roads = sh.STRtree(street)
    avoid = sh.STRtree(exclusions(lines, land, water, zone, cover))
    q = cells.geometries
    missing = q[sh.distance(q, tree.geometries.take(tree.nearest(q))) > 2.2]
    near = sh.STRtree(missing)
    placed = []
    occupied = []
    density = gaussian_filter((cover == 50).astype(float), 4)
    for pt in missing:
        x, y = pt.x, pt.y
        i, j = int((x - E) // 10), int((y - N) // 10)
        if not (0 <= i < cover.shape[1] and 0 <= j < cover.shape[0]) or density[j, i] < 0.65:
            continue
        if avoid.query(pt, predicate="intersects").size:
            continue
        if occupied and any(t.distance(pt) < 1.6 for t in occupied):
            continue
        line = street[roads.nearest(pt)]
        if line.distance(pt) > 45:
            continue
        close = tree.query(pt, predicate="dwithin", distance=31)
        close = sorted(
            (k for k in close if buildings[k][2] == "town"), key=lambda k: (blocks[k].distance(pt), k)
        )
        if len(close) < 2:
            continue
        s = line.project(pt)
        a = line.interpolate(max(0, s - 5))
        b = line.interpolate(min(line.length, s + 5))
        vec = np.array([b.x - a.x, b.y - a.y])
        length = np.linalg.norm(vec)
        if length < 1:
            continue
        u = vec / length
        v = np.array([-u[1], u[0]])
        cluster = near.query(pt, predicate="dwithin", distance=10)
        center = sh.get_coordinates(near.geometries.take(cluster)).mean(axis=0)
        dim = np.clip(5 + len(cluster) * 1.85, 6.8, 12)
        p = Polygon(
            [center + u * dx * dim / 2 + v * dy * 7.2 for dx, dy in ((-1, -1), (1, -1), (1, 1), (-1, 1))]
        )
        free = p.intersection(REG)
        for ix in (tree, avoid):
            for k in sorted(ix.query(p, predicate="intersects")):
                obstacle = ix.geometries[k]
                free = free.difference(obstacle.buffer(0.55, join_style=2) if ix is tree else obstacle)
        for prev in occupied:
            if p.intersects(prev):
                free = free.difference(prev)
        if free.is_empty:
            continue
        g = free.buffer(-1.7, join_style=2).buffer(1.63, join_style=2)
        pieces = [q for q in sh.get_parts(g) if q.area >= 36 and q.distance(pt) < 1]
        if not pieces:
            continue
        p = sh.set_precision(max(pieces, key=lambda r: r.area).simplify(0.06), 0.01)
        if (
            not isinstance(p, Polygon)
            or p.interiors
            or not free.covers(p)
            or p.minimum_clearance < 0.12
            or p.area < 0.69 * p.minimum_rotated_rectangle.area
        ):
            continue
        lv = max(2, min(5, round(float(np.median([buildings[k][4] for k in close[:6]])))))
        seed = zlib.crc32(p.wkb)
        key = f'B-{C["code"]}-EST-{seed:08x}-{zlib.crc32(p.wkb,1):08x}'
        placed.append(
            (
                p,
                key,
                "town",
                round(lv * RULES["referenceLevel"], 2),
                lv,
                seed,
                "estimated",
                [],
                dict(interior=True),
            )
        )
        occupied.append(p.buffer(0.52))
    return placed


def supported(row, z):
    # Do not reshape the terrain on the strength of an inferred lot. Require
    # the entire wall profile and each column to sit on a plausible plinth.
    from grade import wall_profile

    if row[6] != "estimated":
        return True
    geo = row[0]
    rings = row[8].get("ground", [list(geo.exterior.coords)[:-1]])
    cm = [[v for x, y in ring for v in (round((x - E) * 100), round((y - N) * 100))] for ring in rings]
    heights = list(wall_profile(z, cm, 0, 0))
    return math.ceil(max(heights) - 1e-7) - min(heights) <= (21 if "arcade" in row[8] else 73)
