"""Rebuild occupancy, facing directions, connector heights and signal phases from tiles."""

from collections import Counter, defaultdict
from math import cos, sin, hypot, dist
import pickle
import numpy as np
import shapely as sh
from common import E, N, S, OUT, WORK, PREPARED, read, save
from ground_audit import load
from grade import terrain
from streetside import rect, extent, obstacles
from roadside_sources import sources


def audit():
    cfg, tiles, z = load(OUT / 'region')
    for layer in ['roadside', 'bays', 'cables', 'controls', 'halls']:
        assert cfg['layers'][layer]['confidence'] == 'estimated' and cfg['layers'][layer]['pending_survey']
    lib = read(OUT / 'shared/roadside_props.json')['models']
    kit = read(OUT / 'shared/streetside.json')['models']
    structures, lines, land, water, nodes, zone, _ = pickle.load(PREPARED.open('rb'))
    source = list(sources(zone))
    parking = sh.union_all([p for k, p in land if k == 'parking'])
    parking = parking.buffer(0.002)
    sh.prepare(parking)
    mapped = sh.STRtree([p for t, p in source if t.get('amenity') == 'parking_space'])
    restrictions = obstacles(
        lines,
        water,
        zone,
        *[{k: t[field] for k, t in tiles.items()} for field in ('decor', 'joins', 'approaches', 'plants')],
        []
    )
    restrictions['bus'] = sh.STRtree([p.buffer(12) for t, p in source if t.get('highway') == 'bus_stop'])
    restrictions['gate'] = sh.STRtree(
        [
            p.buffer(3.5)
            for t, p in source
            if t.get('barrier') in ('gate', 'lift_gate') or t.get('amenity') == 'parking_entrance'
        ]
    )
    restrictions['house'] = sh.STRtree([p for p, *_ in structures])
    restrictions['kit'] = sh.STRtree(
        [
            extent(r, kit[r[0]], E + i * S, N + j * S)[0]
            for (i, j), t in tiles.items()
            for r in t['streetKit']
            if r[8] != -2
        ]
    )
    incoming = defaultdict(list)
    controls = []
    stripes = []
    stats = Counter()
    faults = Counter()
    poles = {}
    cables = []
    footprints = []
    overheads = []
    used = set()
    grades = []
    for (i, j), tile in tiles.items():
        X, Y = E + i * S, N + j * S
        for k, w, b, _, coords, key, *_ in tile['ways']:
            if b or k not in ('residential', 'unclassified', 'living_street', 'primary', 'secondary', 'tertiary'):
                continue
            pts = np.reshape(coords, (-1, 2)) / 100 + [X, Y]
            flow = tile['oneWay'].get(str(key), 0)
            for a, b in zip(pts, pts[1:]):
                for u, v, sign in [(a, b, -1), (b, a, 1)]:
                    xy = tuple(np.round(u, 2))
                    if not flow or flow == sign:
                        incoming[xy].append(u - v)
        controls.extend([(X + x, Y + y, a, t, src) for x, y, a, t, src in tile['controls']])
        stripes.extend([(X + x, Y + y, a) for x, y, a, w in tile['joins']])
        for code, kind, _, _, _, c, _ in tile['passages']:
            used.add(code)
            if kind not in ('steps', 'footway', 'path', 'pedestrian', 'cycleway'):
                grades.extend(abs(a[3] - b[3]) / dist(a[:2], b[:2]) for a, b in zip(c, c[1:]))
    # Derive junction degree from the uncut source. A tile overlap adds
    # two different clip ends along the same arm of an ordinary through road.
    adj = defaultdict(set)
    drives = []
    for g, k, _, raised, *_ in lines:
        if raised or k not in (
            'residential',
            'unclassified',
            'living_street',
            'primary',
            'secondary',
            'tertiary',
            'service',
        ):
            continue
        pts = [(round(x, 2), round(y, 2)) for x, y in g.coords]
        for a, b in zip(pts, pts[1:]):
            if a != b:
                adj[a].add(b)
                adj[b].add(a)
        if k == 'service':
            drives.extend((sh.Point(pts[0]), sh.Point(pts[-1])))
    entrances = sh.STRtree(drives)
    roads = sh.STRtree([sh.Point(p) for p, neighbors in adj.items() if len(neighbors) >= 3])
    for x, y, *_ in controls:
        faults['notJunction'] += int(not roads.query(sh.Point(x, y), predicate='dwithin', distance=0.025).size)
    for (i, j), tile in tiles.items():
        X, Y = E + i * S, N + j * S
        for x, y, a, w, l, src in tile['bays']:
            q = rect(X + x, Y + y, a, -w / 2, -l / 2, w / 2, l / 2)
            footprints.append(q)
            stats['mappedBay' if src else 'estimatedBay'] += 1
            faults['baySource'] += int(
                not (len(mapped.query(q, predicate='intersects')) if src else parking.covers(q))
            )
            faults['driveway'] += int(bool(entrances.query(q, predicate='dwithin', distance=2.99).size))
            faults['junctionBay'] += int(bool(roads.query(q, predicate='dwithin', distance=6.95).size))
        for row in tile['streetKit']:
            m = kit[row[0]]
            if m['sign']:
                stats[m['kind']] += 1
        cables.extend(tile['cables'])
        for idx, u, v, h, a, src, t, axis, *owner in tile['roadside']:
            m = lib[idx]
            name = m['id'][9:]
            stats[name] += 1
            if src:
                stats['sourced_' + name] += 1
            (l, _, b), (r, _, f) = m['boundsM']
            x, y = X + u, Y + v
            q = rect(x, y, a, l, b, r, f)
            if name == 'sign_roof':
                house = tile['b'][owner[0]]
                roof = sh.Polygon(np.reshape(house[7][0], (-1, 2)) / 100 + [X, Y])
                faults['roof'] += int(not roof.contains(q) or abs(house[8] / 20 + house[2] - h) > 0.002)
                continue
            if m['category'] == 'pole':
                poles[x - E, y - N] = [
                    (x - E + cos(a) * v + sin(a) * z0, y - N + sin(a) * v - cos(a) * z0, h + d)
                    for v, d, z0 in (m['attachmentsM']['crossarm_1_' + str(k)] for k in (1, 2, 4))
                ]
                overheads.append(q)
                q = sh.Point(x, y).buffer(0.2)
            elif m['category'] == 'signal':
                overheads.append(q)
                q = sh.Point(x, y).buffer(0.24)
                if name.endswith('pedestrian'):
                    sx, sy, sa = min(stripes, key=lambda p: dist(p[:2], (x, y)))
                    faults['pedFacing'] += int((sx - x) * sin(a) - (sy - y) * cos(a) <= 0)
                    controls_near = [c for c in controls if dist((sx, sy), c[:2]) < 11]
                    faults['pedClock'] += int(
                        not any(c[3] == t and axis == int(abs(sin(sa - c[2])) < 0.70710678) for c in controls_near)
                    )
                else:

                    def matches(c):
                        if c[3] != t or dist((x, y), c[:2]) > 16:
                            return False
                        p = roads.geometries[roads.nearest(sh.Point(c[:2]))]
                        return any(
                            hypot(dx, dy) > 0 and (dy * cos(a) - dx * sin(a)) > 0.998 * hypot(dx, dy)
                            for dx, dy in incoming[p.coords[0]]
                        ) and axis == int(abs(sin(a - c[2])) < 0.70710678)

                    faults['carFacingOrClock'] += int(not any(matches(c) for c in controls))
            footprints.append(q)
    stats['controls'] = len(controls)
    stats['mappedControls'] = sum(c[-1] for c in controls)
    # The same poles are already represented by their actual bases above.
    props = {key: [r for r in t['decor'] if r[0] != 1] for key, t in tiles.items()}
    extras = []
    for (i, j), rows in props.items():
        for k, u, v, a, *_ in rows:
            d, l = (
                (1.21, 2.725)
                if k in (2, 3, 11)
                else (0.525, 1.115) if k in (4, 5) else (0.62, 0.62) if k in (6, 7) else (0.29, 0.29)
            )
            extras.append(rect(E + i * S + u, N + j * S + v, a, -l, -d, l, d))
    restrictions['fixed'] = sh.STRtree(extras + water + [zone])
    for name, tree in restrictions.items():
        faults[name] = len(set(tree.query(footprints, predicate='intersects')[0]))
    for name, polys in [('groundOverlap', footprints), ('mastOverlap', overheads)]:
        a, b = sh.STRtree(polys).query(polys, predicate='intersects')
        faults[name] = int((a < b).sum())
    faults['armWall'] = len(restrictions['house'].query(overheads, predicate='intersects')[0])
    anchored = {tuple(round(c, 3) for c in anchor): p for p, row in poles.items() for anchor in row}
    connected = set()
    clearance = []
    for a, b in cables:
        for pt in (a, b):
            if tuple(pt) in anchored:
                connected.add(anchored[tuple(pt)])
            else:
                faults['looseEnd'] += 1
        line = sh.LineString([(E + x, N + y) for x, y, _ in (a, b)])
        faults['wireWall'] += int(bool(restrictions['house'].query(line, predicate='intersects').size))
        for f in np.linspace(0, 1, 49):
            x, y, level = [u + f * (v - u) for u, v in zip(a, b)]
            clearance.append(level - 4 * f * (1 - f) * min(1.1, line.length * 0.02) - terrain(z, x, y))
    faults['isolated'] = len(set(poles) - connected)
    faults['lowWire'] = int(sum(d < 5.5 for d in clearance))
    closed = read(WORK / 'closed-passages.json')
    assert not used.intersection(r[0] for r in closed)
    summary = dict(
        counts=dict(stats),
        wires=len(cables),
        minHeight=min(clearance, default=None),
        maxGrade=max(grades, default=0),
        closed=len(closed),
        open=len(used),
        faults=dict(faults),
    )
    save(WORK / 'roadside-audit.json', summary)
    print(summary)
    assert not any(faults.values())


if __name__ == '__main__':
    audit()
