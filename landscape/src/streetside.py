"""Seeded frontage and yard dressing. XY in this module is east/north in metres."""

from collections import Counter, defaultdict
from math import atan2, cos, sin, hypot, ceil, floor as down
import random
from shapely import Point, Polygon, LineString, STRtree
from common import *
from grade import terrain


# Local +Z is outward (sin yaw, -cos yaw). Use the bounding union of all LODs.
def rect(x, y, a, left, back, right, front):
    c, s = cos(a), sin(a)
    return Polygon(
        [
            (x + c * u + s * v, y + s * u - c * v)
            for u, v in [(left, back), (right, back), (right, front), (left, front)]
        ]
    )


def extent(row, model, x0, y0):
    _, u, v, z, a, scale, *_ = row
    (l, b, k), (r, t, f) = model["bounds"]
    return rect(x0 + u, y0 + v, a, l * scale, k * scale, r * scale, f * scale), z + b * scale, z + t * scale


def obstacles(lines, water, zone, props, joins, access, roots, nodes):
    roads = [l.buffer(w / 2 + 0.04, quad_segs=5) for l, k, w, b, *_ in lines if not b or k == "rail"]
    fixed = list(water) + [zone] + [Point(x, y).buffer(5) for x, y, *_ in nodes]
    stairs = []
    zebra = []
    vegetation = []
    for (i, j), data in roots.items():
        a, b = E + i * S, N + j * S
        for k, u, v, ang, *_ in props[i, j]:
            l, d = (
                (2.76, 1.25)
                if k in (2, 3, 11)
                else (1.16, 0.58) if k in (4, 5) else (0.74, 0.74) if k in (6, 7) else (0.48, 0.48)
            )
            fixed.append(rect(a + u, b + v, ang, -l, -d, l, d))
        for u, v, ang, width in joins[i, j]:
            zebra.append(rect(a + u, b + v, ang, -1.8, -width / 2 - 1.4, 2.3, width / 2 + 1.4))
        for u, v, ang, _, _, _, length in access[i, j]:
            stairs.append(rect(a + u, b + v, ang, -0.25, -0.91, length + 0.2, 0.91))
        vegetation.append(np.frombuffer(data, "<u2").reshape(-1, 3)[:, :2] / 20 + [a, b])
    doors = [Point(*xy).buffer(2.2) for xy in read(PRIVATE / "doors.json")]
    doors += [sh.from_geojson(s) for s in read(PRIVATE / "entry-access.json")]
    return {
        k: STRtree(v)
        for k, v in dict(
            road=roads,
            fixed=fixed,
            stairs=stairs,
            crossing=zebra,
            door=doors,
            plants=sh.points(np.concatenate(vegetation)),
        ).items()
    }


def ground_limits(z, p):
    # Extrema on the piecewise planar terrain occur at a corner, a grid vertex
    # inside the footprint, or a side crossing a vertical, horizontal or diagonal edge.
    corners = [(x - E, y - N) for x, y in p.exterior.coords]
    samples = []
    for (x, y), (u, v) in zip(corners, corners[1:]):
        samples.append(terrain(z, x, y) / 20)
        for a, b in ((x, u), (y, v), (x + y, u + v)):
            for t in range(down(min(a, b) / 5) * 5 + 5, ceil(max(a, b) / 5) * 5, 5):
                d = (t - a) / (b - a)
                samples.append(terrain(z, x + d * (u - x), y + d * (v - y)) / 20)
    a, b, c, d = p.bounds
    for i in range(ceil((a - E) / 5), down((c - E) / 5) + 1):
        for j in range(ceil((b - N) / 5), down((d - N) / 5) + 1):
            if p.covers(Point(E + i * 5, N + j * 5)):
                samples.append(z[j, i] / 20)
    return min(samples), max(samples)


def place(groups, lines, water, zone, props, joins, access, roots, nodes, z, yards):
    # streetKit rows: model, local east/north, absolute elevation, yaw in radians,
    # scale, night light, tile building index, edge (-1 ground, -2 roof), bay, lettering.
    models = read(OUT / "shared/streetside.json")["models"]
    by_kind = defaultdict(list)
    for n, m in enumerate(models):
        by_kind[m["kind"]].append(n)
    obstacles_by_type = obstacles(lines, water, zone, props, joins, access, roots, nodes)
    roads = [
        (l, k, w)
        for l, k, w, b, *_ in lines
        if not b
        and w >= 2.55
        and k not in ("rail", "footway", "steps", "path", "track", "cycleway", "motorway", "trunk")
    ]
    net = STRtree([l for l, *_ in roads])
    owners = []
    polys = []
    for (i, j), rows in groups.items():
        for owner, row in enumerate(rows):
            rings = [np.reshape(r, (-1, 2)) * 0.01 + [E + i * S, N + j * S] for r in row[7]]
            polys.append(Polygon(rings[0], rings[1:]))
            owners.append((i, j, owner, row))
    houses = STRtree(polys)
    occupied = defaultdict(list)
    out = defaultdict(list)
    words = Counter()
    counts = Counter()
    neighbours = defaultdict(list)

    def busy(q, k="road", dist=0):
        return obstacles_by_type[k].query(q, predicate="dwithin", distance=dist).size > 0

    def drop(kind, x, y, angle, level=0, edge=-1, slot=-1, scale=1, word=-1):
        ident = rng.choice(by_kind[kind])
        m = models[ident]
        anchor = m["anchor"]
        wall = anchor == "wall"
        roof = anchor == "roof"
        lit = bool(m["lamp"] and rng.random() < 0.57)
        row = [
            ident,
            round(x - E - i * S, 4),
            round(y - N - j * S, 4),
            round(level, 4),
            round(angle, 7),
            round(scale, 3),
            int(lit),
            owner,
            edge,
            slot,
            word,
        ]
        q, bottom, top = extent(row, m, E + i * S, N + j * S)
        band = None
        if not REG.covers(q):
            return False
        if roof:
            if not poly.contains(q.buffer(0.48)) or any(
                jj != idx for jj in houses.query(q, predicate="intersects")
            ):
                return False
        else:
            if (
                houses.query(q, predicate="intersects").size
                or busy(q, "stairs", 0.13)
                or busy(q, "crossing", 0.1)
                or busy(q, "fixed", 0.1)
                or busy(q, "plants", 0.52)
            ):
                return False
            if busy(q, dist=0.15 if wall else 1.21):
                return False
            if wall and any(jj != idx for jj in houses.query(q, predicate="dwithin", distance=0.89)):
                return False
            lo, hi = ground_limits(z, q)
            if wall:
                if bottom - hi < (3.02 if kind == "blade" else 2.24):
                    return False
                if top > floor + height - 0.2 or poly.distance(q) > 0.012:
                    return False
            else:
                if busy(q, "door", 0.05) or hi - lo > 0.074:
                    return False
                if houses.query(q, predicate="dwithin", distance=0.2).size:
                    return False
                if kind == "trellis" and any(
                    (yards[round((v - N) / 2), round((u - E) / 2)] & 15) != 7 for u, v in q.exterior.coords
                ):
                    return False
                if owner >= 0 and q.distance(LineString([at(center, 0), at(center, 3)])) < 0.76:
                    return False
                if owner < 0 and houses.query(q, predicate="dwithin", distance=1.0).size:
                    return False
                if top > 1.5 and houses.query(q, predicate="dwithin", distance=0.85).size:
                    return False
                row[3] = ceil(hi * 10000) / 10000
                top += row[3]
                bottom = row[3] - 0.1
                if kind != "trellis":
                    # Reserve another 1.2 m clear width on the public side.
                    band = (
                        sh.transform(q, lambda a: a + [sin(angle) * 1.21, -cos(angle) * 1.21])
                        .union(q)
                        .convex_hull
                    )
                    if (
                        busy(band, "stairs")
                        or busy(band, "fixed")
                        or busy(band, "plants", 0.35)
                        or houses.query(band, predicate="intersects").size
                    ):
                        return False
        cx, cy = int(x // 6), int(y // 6)
        for xi in range(cx - 1, cx + 2):
            for yi in range(cy - 1, cy + 2):
                for other, b, t, clear in occupied.get((xi, yi), ()):
                    if b < top + 0.05 and t > bottom - 0.05 and q.distance(other) < 0.11:
                        return False
                    if anchor == "ground" and clear is not None and clear.intersects(q):
                        return False
                    if band is not None and t > bottom and b < top and band.intersects(other):
                        return False
        occupied[cx, cy].append((q, bottom, top, band))
        out[i, j].append(row)
        counts[kind] += 1
        if m["sign"]:
            # Rotate the supplied generic lettering without changing placement randomness.
            used = Counter(
                other
                for a in range(cx - 2, cx + 3)
                for b in range(cy - 2, cy + 3)
                for xx, yy, other in neighbours.get((a, b), ())
                if hypot(xx - x, yy - y) < 12
            )
            row[-1] = min(((word + n) % 10 for n in range(10)), key=lambda k: used[k])
            neighbours[cx, cy].append((x, y, row[-1]))
            words[row[-1]] += 1
        return True

    for idx, (i, j, owner, record) in enumerate(owners):
        key, ty, height, levels, seed, how, shared, rings, base, opt = record
        poly = polys[idx]
        floor = base / 20
        if ty not in ("town", "farm", "factory", "public") or poly.area < 16:
            continue
        rng = random.Random(seed ^ 0x51B1)
        fronts = dict(opt.get("fronts", []))
        density = rng.random()
        if ty in ("town", "public") and not opt.get("clear") and not fronts and rng.random() < 0.31:
            pt = poly.representative_point()
            drop("tank", pt.x, pt.y, 0, floor + height, -2)
        if density < 0.08 or not roads:
            continue
        pts = list(poly.exterior.coords)
        side = 1 if poly.exterior.is_ccw else -1
        for e, (a, b) in enumerate(zip(pts, pts[1:])):
            length = hypot(b[0] - a[0], b[1] - a[1])
            mid = Point((a[0] + b[0]) / 2, (a[1] + b[1]) / 2)
            if e in shared or length < 3 or not len(net.query(mid, predicate="dwithin", distance=22)):
                continue
            dx, dy = (b[0] - a[0]) / length, (b[1] - a[1]) / length
            nx, ny = side * dy, -side * dx
            ang = atan2(nx, -ny)
            l, road, wid = roads[net.nearest(mid)]
            q = l.interpolate(l.project(mid))
            gap = mid.distance(q) - wid / 2
            outward = (q.x - mid.x) * nx + (q.y - mid.y) * ny
            if outward < 0.77 * mid.distance(q) or gap > 17:
                continue
            arcade = opt.get("arcade")
            canopy = arcade and arcade[0] == e
            slots = arcade[1] if canopy else fronts.get(e, max(1, down(length / 5 + 0.5)))
            step = length / slots
            shop = (
                ty == "town"
                and (not opt.get("clear") or canopy)
                and levels >= 2
                and 2.96 <= height / levels <= 4.8
                and gap > 0.42
                and gap < 12
                and (canopy or e in fronts or (road not in ("service", "track") and length >= 4.6 and seed % 5 >= 2))
            )
            for slot in range(slots):
                center = (slot + 0.5) * step

                def at(u, v):
                    return a[0] + u * dx + v * nx, a[1] + u * dy + v * ny

                word = rng.randrange(10)
                door = Point(*at(center, 0.1))
                curb = l.interpolate(l.project(door))
                visible = (
                    shop
                    and not houses.query(LineString([door, curb]), predicate="intersects").size
                    and curb.distance(door) < wid / 2 + 12
                )
                mounted = False
                if visible and step >= 3.65 and rng.random() < 0.34 + 0.46 * density:
                    band = min(3.1, height / levels - 0.16)
                    if not canopy and rng.random() < 0.35 and levels >= 2:
                        mounted = drop(
                            "blade", *at(slot * step + 0.34, 0.004), ang, floor + 4.44, e, slot, 0.78, word
                        )
                    else:
                        category = "fascia" if rng.random() < 0.8 else "banner"
                        mounted = drop(
                            category,
                            *at(center, 0.004),
                            ang,
                            floor + (opt["clear"] - 0.19 if canopy else band),
                            e,
                            slot,
                            min(0.83 if canopy else 0.92, (step - 0.45) / 4.75),
                            word
                        )
                if gap < 1.8 or rng.random() > 0.32 + 0.5 * density:
                    continue
                types = ["planter", "chair", "planter", "bucket", "boxes", "broom", "table", "planter"]
                if (
                    road == "service"
                    and not shop
                    and ty in ("town", "farm")
                    and e not in fronts
                    and wid <= 3.3
                    and gap <= 6
                ):
                    types += ["gas", "laundry", "ladder"]
                if ty == "factory":
                    types = ["pallet", "boxes", "cones", "ladder", "bucket"]
                if visible and step >= 3.65 and not mounted:
                    types += ["board", "board", "chair", "parasol"]
                if gap > 6:
                    types += ["canopy", "parasol", "shed", "laundry", "pallet"]
                for offset in [1, -1] if density > 0.67 else [1]:
                    k = rng.choice(types)
                    if k == "board" and mounted:
                        k = "planter"
                    depth = max(m["bounds"][1][2] for m in (models[t] for t in by_kind[k]))
                    u = center + offset * step * 0.33
                    # Large objects need extra room under existing eaves and balconies.
                    setback = (
                        1.02
                        if k in ("canopy", "shed", "parasol", "ladder", "laundry", "board")
                        else 0.64 if seed % 4 == 0 or ty == "factory" else 0.24
                    )
                    if drop(k, *at(u, depth + setback), ang, word=word if k == "board" else -1):
                        if k == "board":
                            mounted = True
                        elif k in ("chair", "planter", "boxes") and density > 0.58:
                            drop(
                                "planter" if k == "planter" else "chair",
                                *at(u + offset * 0.91, 0.45 + setback),
                                ang
                            )
    # Open loading yards, vacant courtyards and vegetable beds. Use only free cells.
    for i, j in groups:
        owner = -1
        rng = random.Random(17381 + i * 33 + j * 997)
        local = yards[j * 250 : j * 250 + 250, i * 250 : i * 250 + 250] & 15
        for v, u in np.argwhere(np.isin(local[::2, ::2], [3, 5, 7, 9])):
            use = local[2 * v, 2 * u]
            x = E + i * S + 4 * int(u)
            y = N + j * S + 4 * int(v)
            if rng.random() > (0.16 if use == 7 else 0.025):
                continue
            if use == 7:
                k = "trellis"
            elif use == 5:
                k = rng.choice(["pallet", "cones", "shed", "boxes"])
            elif use in (3, 9):
                k = rng.choice(["canopy", "parasol", "table", "planter", "chair", "shed"])
            else:
                continue
            # Loose clusters on aggregate and concrete, never a regular grid on open land.
            if use != 7:
                x += rng.uniform(-1.2, 1.2)
                y += rng.uniform(-1.2, 1.2)
            drop(k, x, y, rng.uniform(-0.5, 0.5))
    save(WORK / "streetside-counts.json", dict(counts=counts, words=words))
    return out
