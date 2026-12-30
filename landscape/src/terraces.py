"""Grade steep sites in two benches and connect a plausible entry to a clear verge."""

from common import *
from grade import terrain
from scipy.ndimage import gaussian_filter
from affine import Affine
from rasterio.features import rasterize
from shapely import Point, Polygon, LineString
import math


def regrade(z, buildings, lines, water, zone):
    # Relax adjacent benches together. Retain rail and channel elevations and
    # spread grade changes at road shoulders without moving centrelines.
    tf = Affine(5, 0, E - 2.5, 0, 5, N - 2.5)
    masks = [(l.buffer(width / 2 + 2), 1) for l, k, width, *_ in lines if width >= 1 and k != "rail"]
    masks.extend((l.buffer(4), 2) for l, k, *_ in lines if k == "rail")
    # Include the support nodes of triangles at the waterline, including
    # channel endpoints between samples. Raster cells are 5 m wide.
    masks.extend((g.buffer(2.55), 2) for g in water + [zone] if not g.is_empty)
    fixed = (
        rasterize(masks, transform=tf, out_shape=z.shape, all_touched=True, dtype="uint8")
        if masks
        else np.zeros(z.shape, "uint8")
    )
    sites = []
    for poly, _, ty, *_ in buildings:
        if ty == "station":
            continue
        a, b, c, d = poly.bounds
        ii = np.arange(max(0, int((a - E) // 5) - 2), min(z.shape[1], int((c - E) // 5) + 4))
        jj = np.arange(max(0, int((b - N) // 5) - 2), min(z.shape[0], int((d - N) // 5) + 4))
        ix = np.ix_(jj, ii)
        if np.ptp(z[ix]) < 42:
            continue
        x, y = np.meshgrid(E + ii * 5, N + jj * 5)
        dist = sh.distance(poly, sh.points(x, y))
        weight = np.clip((12 - dist) / 7, 0, 1)
        if (dist < 4).sum() > 1:
            sites.append((ix, dist < 4, weight * weight * (3 - 2 * weight)))
    surface = z.astype(float)
    # 5 cm units: 3.7 m land, 2.4 m near roads, zero along channels and rails.
    cap = np.choose(fixed, [74.0, 48.0, 0.0])
    for _ in range(9):
        sums = np.zeros_like(surface)
        weights = np.zeros_like(surface)
        for ix, inside, weight in sites:
            v = surface[ix]
            rim = v[inside]
            if np.ptp(rim) < 60:
                continue
            mid = (rim.max() + rim.min()) * 0.5
            target = np.clip(v, mid - 25, mid + 25)
            sums[ix] += (target - v) * weight
            weights[ix] += weight
        move = sums / np.maximum(weights, 1)
        surface += 0.52 * move + 0.48 * gaussian_filter(move, 1.2)
        surface = np.clip(surface, z - cap, z + cap)
    # A bank pins the low side. Solve dry-side cuts jointly and carry the
    # constraint to neighbouring pads, so a cut cannot strand an adjacent shed.
    for _ in range(6):
        limit = surface.copy()
        for ix, inside, weight in sites:
            v = surface[ix]
            rim = v[inside]
            if np.ptp(rim) < 72:
                continue
            cut = np.clip(v - rim.min() - 58, 0, 48) * weight
            limit[ix] = np.minimum(limit[ix], v - cut)
        delta = surface - limit
        delta = 0.68 * delta + 0.32 * gaussian_filter(delta, 1.0)
        delta[fixed == 2] = 0
        surface = np.maximum(z - cap, surface - delta)
    return np.rint(surface).astype(z.dtype)


def approaches(buildings, lines, water, zone, decor, z, groups):
    roads = [
        (l, w)
        for l, k, w, b, *_ in lines
        if not b and w >= 2.5 and k not in ("rail", "track", "cycleway", "path")
    ]
    net = sh.STRtree([l for l, w in roads])
    footprints = [p for p, *_ in buildings]
    blocked = footprints + water + [zone] + [l.buffer(w / 2 + 0.12) for l, k, w, b, *_ in lines if not b]
    for (i, j), items in decor.items():
        blocked.extend(
            Point(E + i * S + x, N + j * S + y).buffer(3 if kind in (2, 3, 11) else 1.3)
            for kind, x, y, *_ in items
        )
    obstacles = sh.STRtree(blocked)
    where = {b[0]: (i, j, b[8] / 20) for (i, j), rows in groups.items() for b in rows}
    result = {key: [] for key in groups}
    reserved = []
    for p, key, ty, height, lv, seed, how, shared, opt in buildings:
        if key not in where or not roads or ty in ("station", "tank", "temple") or "ground" in opt:
            continue
        i, j, floor = where[key]
        pts = p.exterior.coords
        choices = []
        if floor - z[round((p.centroid.y - N) / 5), round((p.centroid.x - E) / 5)] / 20 < 0.13 and p.area < 110:
            continue
        for edge, (a, b) in enumerate(zip(pts, pts[1:])):
            length = math.dist(a, b)
            if length < 2.7 or edge in shared:
                continue
            mid = Point((a[0] + b[0]) / 2, (a[1] + b[1]) / 2)
            if not net.query(mid, predicate="dwithin", distance=24).size:
                continue
            road, width = roads[net.nearest(mid)]
            count = max(1, round(length / (5 if edge in opt.get("fronts", []) else 3.5)))
            for slot in sorted(range(count), key=lambda v: abs(v + 0.5 - count / 2))[:5]:
                x, y = LineString([a, b]).interpolate((slot + 0.5) / count, normalized=True).coords[0]
                q = road.interpolate(road.project(Point(x, y)))
                length2 = math.hypot(q.x - x, q.y - y)
                run = length2 - width / 2 - 0.55
                if not 1.4 < run < 20:
                    continue
                side = 1 if p.exterior.is_ccw else -1
                dx, dy = side * (b[1] - a[1]) / length, -side * (b[0] - a[0]) / length
                if (q.x - x) * dx + (q.y - y) * dy < 0.84 * length2:
                    continue

                def ground(t):
                    return terrain(z, x - E + dx * t, y - N + dy * t) / 20

                if floor - ground(0) < 0.23 or floor - ground(run) < 0.22:
                    continue
                depth = min(7.0, run)
                rise = floor - ground(depth)
                if not 0.23 < rise < depth * 0.56:
                    continue
                rect = Polygon(
                    [
                        (x + dx * u - dy * v, y + dy * u + dx * v)
                        for u, v in [(0.08, -0.77), (run, -0.77), (run, 0.77), (0.08, 0.77)]
                    ]
                )
                if not REG.covers(rect) or len(obstacles.query(rect, predicate="intersects")):
                    continue
                # Test both sides of the flight, not only the centre of its lower landing.
                if rise > 2.7 or any(
                    terrain(z, x - E + dx * t - dy * w, y - N + dy * t + dx * w) / 20
                    > floor - t * rise / depth + 0.035
                    for t in np.arange(0.1, depth + 0.01, 0.35)
                    for w in (-0.70, 0, 0.70)
                ):
                    continue
                choices.append((rise + 0.02 * run, x, y, dx, dy, depth, rise, run, rect))
        for _, x, y, dx, dy, depth, rise, run, rect in sorted(choices, key=lambda row: row[0]):
            if reserved and any(g.intersects(rect) for g in reserved):
                continue
            reserved.append(rect)
            result[i, j].append(
                [
                    round(x - E - i * S, 3),
                    round(y - N - j * S, 3),
                    round(math.atan2(dy, dx), 6),
                    floor,
                    round(depth, 3),
                    round(rise, 3),
                    round(run, 3),
                ]
            )
            break
    return result
