"""Place deterministic roadside equipment in projected metres before clipping tiles."""

from collections import Counter, defaultdict
from math import sin, cos, atan2, ceil, hypot, pi, dist
import zlib
import shapely as sh
import numpy as np
from common import ROOT, E, N, S, REG, WORK, save, read
from roadside_sources import sources
from streetside import obstacles, rect, extent, ground_limits
from grade import terrain


def local(x, y):
    i, j = int((x - E) // S), int((y - N) // S)
    return (i, j), round(x - E - i * S, 3), round(y - N - j * S, 3)


def junctions(lines, flows):
    graph = defaultdict(list)
    for line, k, w, b, _, key in lines:
        if (
            b
            or line.is_empty
            or k not in ('primary', 'secondary', 'tertiary', 'residential', 'unclassified', 'living_street')
        ):
            continue
        flow = flows.get(zlib.crc32(key.encode()), 0)
        pts = list(line.coords)
        for a, c in zip(pts, pts[1:]):
            if dist(a, c) < 0.02:
                continue
            for p, q, sign in [(a, c, -1), (c, a, 1)]:
                angle = atan2(p[1] - q[1], p[0] - q[0])
                graph[tuple(round(x, 2) for x in p)].append((w, angle, not flow or sign == flow, k))
    for key, items in sorted(graph.items()):
        arms = []
        for arm in sorted(items, reverse=True):
            if all(cos(arm[1] - u[1]) < 0.92 for u in arms):
                arms.append(arm)
        if len(arms) >= 3:
            yield sh.Point(key), arms


def layout(groups, lines, water, zone, props, joins, access, roots, nodes, z, kit, land, flows):
    lib = read(ROOT / 'sample/shared/roadside_props.json')['models']
    names = {m['id'][9:]: i for i, m in enumerate(lib)}
    old = read(ROOT / 'sample/shared/streetside.json')['models']
    data = {key: dict(roadside=[], controls=[], bays=[], cables=[], halls=[]) for key in groups}
    tally = Counter()
    source = list(sources(zone))
    addresses = [p.centroid for t, p in source if t.get('shop')]
    shops = sh.STRtree(addresses)
    bus = [
        p.buffer(12)
        for t, p in source
        if t.get('highway') == 'bus_stop' or t.get('public_transport') in ('platform', 'stop_position')
    ]
    gates = [
        p.buffer(3.5)
        for t, p in source
        if t.get('barrier') in ('gate', 'lift_gate') or t.get('amenity') == 'parking_entrance'
    ]
    walks = obstacles(lines, water, zone, props, joins, access, roots, [])
    buildings = []
    furniture = []
    roofs = []
    polys = {}
    for (i, j), homes in groups.items():
        a, b = E + i * S, N + j * S
        for n, row in enumerate(homes):
            rings = [np.reshape(r, (-1, 2)) * 0.01 + [a, b] for r in row[7]]
            p = sh.Polygon(rings[0], rings[1:])
            buildings.append(p)
            polys[i, j, n] = p
        for row in kit[i, j]:
            p, _, _ = extent(row, old[row[0]], a, b)
            if row[8] == -2:
                roofs.append(p)
            else:
                furniture.append(p)
    houses = sh.STRtree(buildings)
    top = sh.STRtree(roofs)
    cross = list(junctions(lines, flows))
    graph = sh.STRtree([p for p, arms in cross])
    block = sh.STRtree(bus + gates + furniture)
    bridges = sh.STRtree([g.buffer(w / 2 + 0.35) for g, k, w, b, *_ in lines if b])
    # For parking keep even shallow forks and short drive entrances clear.
    # Signal eligibility separately requires distinct approach directions.
    paths = defaultdict(set)
    entrances = []
    for line, k, width, b, *_ in lines:
        if b or k not in (
            'residential',
            'unclassified',
            'living_street',
            'tertiary',
            'primary',
            'secondary',
            'service',
        ):
            continue
        pts = [tuple(round(c, 2) for c in pt) for pt in line.coords]
        for a, d in zip(pts, pts[1:]):
            if a != d:
                paths[a].add(d)
                paths[d].add(a)
        if k == 'service' and pts:
            entrances.extend([sh.Point(pts[0]), sh.Point(pts[-1])])
    guard = sh.STRtree(
        [p.buffer(max(7.15, arms[0][0] / 2 + 4)) for p, arms in cross]
        + [sh.Point(p).buffer(7.15) for p, n in paths.items() if len(n) >= 3]
    )
    driveways = sh.STRtree(entrances)
    used = defaultdict(list)
    mast_envelopes = []
    for (i, j), rows in props.items():
        for kind, x, y, az, *_ in rows:
            if kind == 1:
                mast_envelopes.append(rect(E + i * S + x, N + j * S + y, az + pi / 2, -1.64, -1.12, 1.1, 0.33))
    mast_heads = sh.STRtree(mast_envelopes)
    signal_heads = []

    def intersects(tree, p, d=0):
        return bool(tree.query(p, predicate='dwithin', distance=d).size)

    def clear(q, margin=0.05, building=0.16):
        return REG.covers(q) and not any(
            intersects(tree, q, d)
            for tree, d in [
                (houses, building),
                (bridges, 0.1),
                (walks['road'], margin),
                (walks['crossing'], 0.1),
                (walks['stairs'], 0.25),
                (walks['door'], 0.1),
                (block, 0.12),
                (walks['fixed'], 0.08),
                (walks['plants'], 0.47),
            ]
        )

    def reserve(p):
        x, y = p.centroid.coords[0]
        i, j = int(x // 10), int(y // 10)
        bucket = [used[a, b] for a in range(i - 1, i + 2) for b in range(j - 1, j + 2)]
        if any(p.distance(q) < 0.09 for cell in bucket for q in cell):
            return False
        used[i, j].append(p)
        return True

    # Rows store library index, local xy, absolute base, yaw, mapped support,
    # phase offset (-1 static) and phase axis. +Z faces (sin yaw,-cos yaw).
    def put(name, x, y, yaw, mapped=False, offset=-1, axis=0):
        tile, u, v = local(x, y)
        if tile not in data:
            return False
        x, y = E + tile[0] * S + u, N + tile[1] * S + v
        idx = names[name]
        m = lib[idx]
        a = round(yaw, 6)
        signal = name.startswith('signal')
        (l, _, b), (r, _, f) = m['boundsM']
        box = rect(x, y, a, l, b, r, f)
        q = sh.Point(x, y).buffer(0.24) if signal else box
        if signal and (
            intersects(houses, box, 0.12)
            or intersects(bridges, box, 0.15)
            or intersects(mast_heads, box, 0.08)
            or any(box.distance(p) < 0.08 for p in signal_heads)
        ):
            return False
        if not clear(q, 0.2 if signal else 1.24, 0.85 if signal else 1.22):
            return False
        if not mapped and not signal and intersects(guard, q):
            return False
        lo, hi = ground_limits(z, q)
        if hi - lo > 0.085:
            return False
        if not signal:
            band = rect(x, y, a, l, b, r, f + 1.21)
            if not clear(band, 0.0, 0.1):
                return False
        else:
            # Keep either side of the mast open, away from the vehicle envelope.
            options = [rect(x, y, a, min(0, k * 1.48), -0.31, max(0, k * 1.48), 0.31) for k in [-1, 1]]
            band = next((p for p in options if clear(p, 0.02)), None)
            if band is None:
                return False
        if not reserve(band):
            return False
        data[tile]['roadside'].append([idx, u, v, ceil(hi * 1000) / 1000, a, int(mapped), offset, axis])
        if signal:
            signal_heads.append(box)
        tally[name] += 1
        if mapped:
            tally['sourced_' + name] += 1
        return True

    mapped = defaultdict(list)
    for t, p in source:
        if t.get('highway') == 'traffic_signals' and len(graph):
            j = int(graph.nearest(p))
            if graph.geometries[j].distance(p) < 24:
                mapped[j].append((p, t.get('traffic_signals:direction')))
    roads = [
        (l, w, k, key)
        for l, k, w, b, _, key in lines
        if not b
        and not l.is_empty
        and k in ('primary', 'secondary', 'tertiary', 'unclassified', 'residential', 'service')
    ]
    net = sh.STRtree([l for l, *_ in roads])
    # Surveyed cabinets, poles, sign points and spaces take precedence over estimates.
    for t, p in source:
        if p.geom_type != 'Point' or not len(net):
            continue
        name = None
        if t.get('advertising') in ('billboard', 'sign'):
            name = 'sign_post'
        if t.get('power') == 'transformer' or t.get('street_cabinet') == 'power':
            name = 'transformer_medium_green'
        if t.get('power') == 'pole':
            name = 'pole_concrete'
        if name:
            road = roads[net.nearest(p)][0]
            q = road.interpolate(road.project(p))
            put(name, p.x, p.y, atan2(q.x - p.x, p.y - q.y), True)
    parking = [p for k, p in land if k == 'parking' and p.area > 0]
    parking = sh.union_all(parking)
    sh.prepare(parking)

    def bay(x, y, a, w, l, mapped):
        tile, u, v = local(x, y)
        if tile not in data:
            return False
        q = rect(x, y, a, -w / 2, -l / 2, w / 2, l / 2)
        if not mapped and (not parking.covers(q) or intersects(mapped_bays, q, 0.1)):
            return False
        if intersects(guard, q) or intersects(driveways, q, 3) or not clear(q, 0.08) or not reserve(q):
            return False
        data[tile]['bays'].append([u, v, round(a, 6), round(w, 3), round(l, 3), int(mapped)])
        tally['mappedBay' if mapped else 'estimatedBay'] += 1
        return True

    mapped_bays = sh.STRtree([g for t, g in source if t.get('amenity') == 'parking_space' and g.area])
    for t, g in source:
        if t.get('amenity') != 'parking_space' or not g.area:
            continue
        box = g.minimum_rotated_rectangle
        a, b, c = list(box.exterior.coords)[:3]
        if dist(a, b) > dist(b, c):
            a, b, c = c, b, a
        w, l = dist(a, b), dist(b, c)
        if 1.65 < w < 4.1 and 3.2 < l < 7:
            bay(box.centroid.x, box.centroid.y, atan2(b[1] - a[1], b[0] - a[0]), w - 0.15, l - 0.15, True)
    # Place the station entrance at a clear end of the elevated concourse.
    # Keep all platform tracks, paths, columns and access platforms free.
    for (i, j), rows in groups.items():
        ox, oy = E + i * S, N + j * S
        for n, (_, ty, _, _, _, _, _, _, _, opt) in enumerate(rows):
            if ty != 'station' or not opt.get('piers'):
                continue
            poly = polys[i, j, n]
            piers = sh.STRtree([sh.Point(ox + x, oy + y) for x, y in opt['piers']])
            ztop = max(
                opt.get('deck', 0),
                max(terrain(z, x - E, y - N) / 20 for x, y in poly.exterior.coords) + opt['clear'],
            )
            candidates = []
            for origin, target in zip(poly.exterior.coords, list(poly.exterior.coords)[1:]):
                along = atan2(target[1] - origin[1], target[0] - origin[0])
                for a in (along, along + pi / 2):
                    for x in np.arange(poly.bounds[0] + 2, poly.bounds[2], 2.2):
                        for y in np.arange(poly.bounds[1] + 2, poly.bounds[3], 2.2):
                            if not sh.contains_xy(poly, x, y):
                                continue
                            run = ceil((ztop - terrain(z, x - E, y - N) / 20) * 2.05)
                            site = rect(x, y, a, -1.8, -1.9, run + 1, 1.9)
                            if not poly.contains(site) or intersects(piers, site, 0.62):
                                continue
                            if any(intersects(tree, site, 0.08) for tree in walks.values()) or intersects(
                                block, site
                            ):
                                continue
                            if len(houses.query(site, predicate='intersects')) > 1:
                                continue
                            candidates.append((site.distance(roads[net.nearest(site)][0]), x, y, a, run, site))
                if len(candidates) > 6:
                    break
            for _, x, y, a, run, site in sorted(candidates, key=lambda v: v[:4]):
                if not reserve(site):
                    continue
                bottom = terrain(z, x - E + cos(a) * run, y - N + sin(a) * run) / 20
                data[i, j]['halls'].append(
                    [round(x - ox, 3), round(y - oy, 3), round(a, 6), round(ztop, 3), run, round(ztop - bottom, 3)]
                )
                tally['entrance'] += 1
                break
    signals = []
    for j in sorted(range(len(cross)), key=lambda n: (n not in mapped, n)):
        pt, arms = cross[j]
        x, y = pt.coords[0]
        tile, u, v = local(x, y)
        if tile not in data:
            continue
        measured = j in mapped
        if not measured and (len(arms) < 4 or arms[0][0] < 6 or arms[1][0] < 5.5 or arms[2][0] < 4.2):
            continue
        if not measured and any(pt.distance(p) < 68 for p, _, _ in signals):
            continue
        angle = arms[0][1]
        phase = round(((x - E) * 0.17 + (y - N) * 0.23) % 38, 3)
        for p, a, t in signals:
            if pt.distance(p) < 18:
                phase = (t + 19 * (abs(cos(angle - a)) < 0.70710678)) % 38
                break
        # Direction tags are relative to the OSM way order. Prefer matching
        # approaches when space at the corner is shared by several faces.
        preferred = []
        for p, direction in mapped.get(j, []):
            if direction not in ('forward', 'backward') or not len(net):
                continue
            line = roads[net.nearest(p)][0]
            s = line.project(p)
            a, b = line.interpolate(max(0, s - 2)), line.interpolate(min(line.length, s + 2))
            preferred.append(atan2(b.y - a.y, b.x - a.x) + (pi if direction == 'backward' else 0))

        def priority(arm):
            return min((1 - cos(arm[1] - a) for a in preferred), default=0)

        count = 0
        for width, theta, incoming, k in sorted(arms, key=priority):
            if not incoming or width < 3.2:
                continue
            dx, dy = cos(theta), sin(theta)
            axis = int(abs(cos(angle - theta)) < 0.70710678)
            # A cantilever extends along local +X (to the driver's right).
            for setback in [arms[0][0] / 2 + 1.4, 6.4, 8.4, 10.4, 12.4]:
                success = False
                for side in (-1, 1):
                    px = x + dx * setback + side * dy * (width / 2 + 0.72)
                    py = y + dy * setback - side * dx * (width / 2 + 0.72)
                    name = 'signal_cantilever' if side < 0 and width >= 5.4 else 'signal_upright'
                    if put(
                        name,
                        px,
                        py,
                        theta - pi / 2,
                        measured and (not preferred or priority((width, theta)) < 0.15),
                        phase,
                        axis,
                    ):
                        count += 1
                        success = True
                        break
                if success:
                    break
        if count:
            signals.append((pt, angle, phase))
            tally['signalPointsUsed'] += len(mapped.get(j, []))
            data[tile]['controls'].append([u, v, round(angle, 7), phase, int(measured)])
            tally['mappedJunction' if measured else 'estimatedJunction'] += 1
    for (i, j), rows in joins.items():
        for u, v, angle, width in rows:
            if not signals:
                continue
            x, y = E + i * S + u, N + j * S + v
            pt, base, phase = min(signals, key=lambda r: r[0].distance(sh.Point(x, y)))
            if hypot(x - pt.x, y - pt.y) > 11:
                continue
            dx, dy = cos(angle), sin(angle)
            for side in [-1, 1]:
                for back in [-2.3, 2.8, -3.3, 3.8]:
                    px = x + back * dx + side * dy * (width / 2 + 1.0)
                    py = y + back * dy - side * dx * (width / 2 + 1.0)
                    if put(
                        'signal_pedestrian',
                        px,
                        py,
                        angle + (pi if side == 1 else 0),
                        False,
                        phase,
                        int(abs(sin(angle - base)) < 0.70710678),
                    ):
                        break
    for line, width, k, key in roads:
        seed = zlib.crc32(key.encode())
        d = 3 + seed % 3
        if line.length < 6:
            continue
        for s in np.arange(d, line.length - 2, 2.62):
            a, b = line.interpolate(s - 1), line.interpolate(s + 1)
            q = line.interpolate(s)
            ang = atan2(b.y - a.y, b.x - a.x)
            dx, dy = cos(ang), sin(ang)
            for side in [-1, 1]:
                off = side * (width / 2 + 3.9)
                x, y = q.x + dy * off, q.y - dx * off
                if sh.contains_xy(parking, x, y):
                    bay(x, y, ang, 2.46, 5.1, False)
                if k == 'service' or width < 4.2 or (seed + int(s / 2.62) * 7 + side) % 41:
                    continue
                face = ang + (pi if side == 1 else 0)
                if intersects(shops, sh.Point(x, y), 18) or (
                    k in ('tertiary', 'primary', 'secondary') and (seed + int(s)) % 5 == 0
                ):
                    put('sign_post', x, y, face)
                else:
                    if not intersects(houses, sh.Point(x, y), 17):
                        continue
                    model = ['medium', 'low', 'large'][(seed + int(s)) % 3]
                    put(f'transformer_{model}_' + ('gray' if seed % 3 == 0 else 'green'), x, y, face)
    for (i, j), rows in groups.items():
        for n, (key, ty, h, lv, seed, how, shared, rings, level, opt) in enumerate(rows):
            if ty != 'town' or lv < 2 or opt.get('clear') or opt.get('fronts'):
                continue
            p = polys[i, j, n]
            pt = p.representative_point()
            if not len(net) or (seed % 19 and not intersects(shops, p, 2)):
                continue
            road, width, kind, _ = roads[net.nearest(pt)]
            end = road.interpolate(road.project(pt))
            if kind == 'service' or width < 4.5 or p.distance(road) > 12:
                continue
            a = atan2(end.x - pt.x, pt.y - end.y)
            m = lib[names['sign_roof']]
            (l, _, b), (r, _, f) = m['boundsM']
            q = rect(pt.x, pt.y, a, l, b, r, f)
            if (
                not p.contains(q.buffer(0.58))
                or intersects(top, q, 0.6)
                or len(houses.query(q, predicate='intersects')) != 1
            ):
                continue
            data[i, j]['roadside'].append(
                [
                    names['sign_roof'],
                    round(pt.x - E - i * S, 3),
                    round(pt.y - N - j * S, 3),
                    round(level / 20 + h, 3),
                    round(a, 6),
                    0,
                    -1,
                    0,
                    n,
                ]
            )
            tally['sign_roof'] += 1
    poles = {}
    for (i, j), rows in props.items():
        for row in rows:
            if row[0] != 1:
                continue
            _, u, v, a, seed, *_ = row
            x, y = round(E + i * S + u, 2), round(N + j * S + v, 2)
            yaw = round(a + pi / 2, 6)
            # Serialize bases and crossarm anchors in the same millimetre grid.
            height = round(float(terrain(z, x - E, y - N)) / 20, 3)
            name = 'pole_transformer' if seed % 4 == 0 else 'pole_concrete'
            model = lib[names[name]]
            (l, _, b), (r, _, f) = model['boundsM']
            if intersects(houses, rect(x, y, yaw, l, b, r, f), 0.1):
                name = 'pole_concrete'
            poles[x, y] = (i, j, row, yaw, height, name)
            data[i, j]['roadside'].append([names[name], u, v, height, yaw, 0, -1, 0])
            tally[name] += 1

    def anchors(pt):
        _, _, _, yaw, h, name = poles[pt]
        m = lib[names[name]]['attachmentsM']
        return [
            [
                round(pt[0] - E + cos(yaw) * x + sin(yaw) * z, 3),
                round(pt[1] - N + sin(yaw) * x - cos(yaw) * z, 3),
                round(h + y, 3),
            ]
            for x, y, z in (m['crossarm_1_' + str(k)] for k in (1, 2, 4))
        ]

    # Prefer same-way spans. Bridge harmless OSM way splits along the same
    # verge only when both crossarms are parallel and both endpoints free.
    degree = Counter()
    connected = set()
    traces = defaultdict(list)

    def link(pt, dest):
        i, j, row, _, h, _ = poles[pt]
        edge = tuple(sorted((pt, dest)))
        if edge in connected or max(degree[pt], degree[dest]) >= 2:
            return
        line = sh.LineString([pt, dest])
        if intersects(houses, line, 1.22) or line.intersects(zone) or intersects(bridges, line, 1.2):
            return
        keys = [
            (a, b)
            for a in range(int(line.bounds[0] // 80), int(line.bounds[2] // 80) + 1)
            for b in range(int(line.bounds[1] // 80), int(line.bounds[3] // 80) + 1)
        ]
        if any(line.crosses(t) or line.overlaps(t) for key in keys for t in traces[key]):
            return
        spans = list(zip(anchors(pt), anchors(dest)))
        for a, b in spans:
            sag = min(1.1, dist(a[:2], b[:2]) * 0.02)
            for f in np.linspace(0, 1, 17):
                x, y, level = [u + f * (v - u) for u, v in zip(a, b)]
                if level - 4 * f * (1 - f) * sag - terrain(z, x, y) / 20 < 5.5:
                    return
        data[i, j]['cables'].extend(spans)
        tally['spans'] += 1
        degree.update(edge)
        connected.add(edge)
        for k in keys:
            traces[k].append(line)

    for pt, (i, j, row, _, h, _) in poles.items():
        if len(row) < 8:
            continue
        dest = (round(pt[0] + row[5], 2), round(pt[1] + row[6], 2))
        assert dest in poles
        link(pt, dest)
    points = list(poles)
    index = sh.STRtree([sh.Point(p) for p in points])
    for p in points:
        if degree[p]:
            continue
        angle = poles[p][3]
        nearby = index.query(sh.Point(p), predicate='dwithin', distance=47)
        for q in sorted((points[n] for n in nearby), key=lambda a: (dist(a, p), a)):
            if dist(p, q) < 11 or cos(poles[q][3] - angle) < 0.96:
                continue
            az = atan2(q[1] - p[1], q[0] - p[0])
            if abs(cos(az - angle)) > 0.13:
                continue
            link(p, q)
            if degree[p]:
                break
    # An inferred bare pole with no possible service connection is omitted.
    tally['isolatedOmitted'] = len(poles) - len(degree)
    for (i, j), rows in props.items():

        def kept(row):
            return (round(E + i * S + row[1], 2), round(N + j * S + row[2], 2)) in degree

        rows[:] = [r for r in rows if r[0] != 1 or kept(r)]
        out = data[i, j]['roadside']
        for r in out[:]:
            if lib[r[0]]['category'] == 'pole' and not r[5] and not kept(r):
                tally[lib[r[0]]['id'][9:]] -= 1
                out.remove(r)
    # Old decor carries at most one outgoing span. Keep only valid legacy
    # links. The cable array is authoritative for the new connector geometry.
    for p, (_, _, row, *_) in poles.items():
        if len(row) > 5 and tuple(sorted((p, (round(p[0] + row[5], 2), round(p[1] + row[6], 2))))) not in connected:
            del row[5:]
    save(WORK / 'roadside-counts.json', dict(tally))
    return data
