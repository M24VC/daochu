"""Recess street-facing ground floors and keep columns in the collision rings."""

import math
import zlib
import shapely as sh
from shapely.geometry import Point, Polygon, LineString
from infill import STREETS, ground_options
from common import REG, RULES


def arcades(buildings, lines):
    roads = [(l, k, w, rid) for l, k, w, b, _, rid in lines if not b and k in STREETS]
    net = sh.STRtree([l for l, k, w, rid in roads])
    bt = sh.STRtree([p for p, *_ in buildings])
    for n, (p, key, ty, height, lv, seed, how, shared, opt) in enumerate(buildings):
        if (
            ty != "town"
            or lv < 2
            or height < 5.7
            or p.area < 37
            or p.area > 2600
            or "ground" in opt
            or not roads
        ):
            continue
        pts = list(p.exterior.coords)
        side = 1 if p.exterior.is_ccw else -1
        edges = []
        for edge, (a, b) in enumerate(zip(pts, pts[1:])):
            length = math.dist(a, b)
            if edge in shared or length < 3.7:
                continue
            center = Point((a[0] + b[0]) / 2, (a[1] + b[1]) / 2)
            line, k, w, rid = roads[net.nearest(center)]
            gap = line.distance(center) - w / 2
            if not -0.02 <= gap <= 6.2:
                continue
            s = line.project(center)
            q = line.interpolate(s)
            u = line.interpolate(max(0, s - 4))
            v = line.interpolate(min(s + 4, line.length))
            dx, dy = (b[0] - a[0]) / length, (b[1] - a[1]) / length
            nx, ny = -side * dy, side * dx
            if abs(dx * (u.x - v.x) + dy * (u.y - v.y)) < 0.9 * u.distance(v):
                continue
            if (center.x - q.x) * nx + (center.y - q.y) * ny < 0.82 * center.distance(q):
                continue
            near = bt.query(center, predicate="dwithin", distance=40).size
            if near < 4:
                continue
            chance = (
                0.97 if k in ("primary", "secondary", "tertiary") or w >= 6 else 0.70 if w >= 4.2 else 0.09
            )
            # Keep the row continuous along one way. Dense shop rows are more likely
            # to carry through than isolated residential and service frontages.
            if length > 9 and near > 10 and w >= 4:
                chance = min(1, chance + 0.22)
            if zlib.crc32(rid.encode()) % 100 >= 100 * chance:
                continue
            edges.append((w - gap * 0.38 + min(2, length / 8), length, edge, a, dx, dy, nx, ny))
        if not edges:
            continue
        _, length, edge, a, dx, dy, nx, ny = max(edges)

        def at(x, y):
            return a[0] + x * dx + y * nx, a[1] + x * dy + y * ny

        def box(l, r, b, t):
            return Polygon([at(l, b), at(r, b), at(r, t), at(l, t)])

        # Reach beyond both end walls so a continuous arcade has no side lip.
        depth = 2.65
        inner = sh.set_precision(p.difference(box(-1.7, length + 1.7, -0.35, depth)), 0.01)
        if not isinstance(inner, Polygon) or inner.area < 0.51 * p.area or inner.is_empty:
            continue
        slots = max(1, round(length / opt.get("bay", RULES["bayTarget"])))
        posts = []
        for j in range(slots + 1):
            t = 0.43 + (length - 0.86) * j / slots
            post = sh.set_precision(box(t - 0.19, t + 0.19, 0.14, 0.52), 0.01)
            if p.contains(post) and inner.distance(post) > 1.55:
                posts.append(post)
        if len(posts) < 2:
            continue
        path = LineString([at(0.55, 1.55), at(length - 0.55, 1.55)]).buffer(0.65, cap_style=2)
        # The collision grid has a solid region boundary. A route must fit in full.
        if not REG.covers(path) or not REG.covers(p):
            continue
        if path.intersects(inner) or any(j != n for j in bt.query(path, predicate="intersects")):
            continue
        opt.update(ground_options([inner, *posts], round(min(3.6, max(2.9, height / lv)), 2)))
        opt["arcade"] = [edge, slots, len(posts)]
