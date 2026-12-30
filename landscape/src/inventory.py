from common import *
from extras import extra, excluded
from estimates import infer
from clearance import road_widths, lower_structure, summary
from collections import defaultdict
from collections import Counter
from shapely import Polygon, LineString, Point
from shapely.ops import polygonize
import re, zlib, pickle


def parts(g, kind=Polygon):
    if g.is_empty:
        return
    if isinstance(g, kind):
        yield g
    elif hasattr(g, "geoms"):
        for a in g.geoms:
            yield from parts(a, kind)


def osm(layer):
    p = ROOT.parent / f"osm_extract/out/{CITY}/{CITY}_{layer}.json"

    def xy(t):
        return [FWD.transform(n["lon"], n["lat"]) for n in t.get("geometry", []) if n]

    a, b, c, d = BBOX
    for r in read(p)["elements"]:
        tags = r.get("tags", {})
        bounds = r.get("bounds")
        typ = r["type"]
        key = typ[0] + str(r["id"])
        if bounds and (
            bounds["maxlon"] < a
            or bounds["minlon"] > c
            or bounds["maxlat"] < b
            or bounds["minlat"] > d
        ):
            continue
        if typ == "relation":
            lines = [(m.get("role"), xy(m)) for m in r["members"] if m["type"] == "way"]

            def rings(inner):
                return sh.union_all(
                    list(
                        polygonize([l for k, l in lines if (k == "inner") == inner and len(l) > 1])
                    )
                )

            g = rings(False).difference(rings(True))
        else:
            pts = xy(r)
            if len(pts) < 2:
                continue
            area = layer in ["buildings", "enclosures"] or (
                layer == "water" and len(pts) > 3 and pts[0] == pts[-1]
            )
            g = Polygon(pts) if area and len(pts) > 2 else LineString(pts)
        if not g.is_valid:
            g = sh.make_valid(g)
        if REG.intersects(g):
            yield key, tags, g


def num(v):
    m = re.match(r"\s*(\d+(?:\.\d+)?)", str(v))
    return float(m.group(1)) if m else 0


def overture(layer):
    for d in read(DATA / (layer + ".json"))["rows"]:
        g = sh.transform(sh.from_geojson(d.pop("geometry")), FWD.transform, interleaved=False)
        if not g.is_valid:
            g = sh.make_valid(g)
        if g.intersects(REG):
            yield d["id"], d, g


def collect():
    stats = {}
    ban = []
    land = []
    props = []
    lines = []
    build = []
    water = []
    estimated_rivers = []
    counts = Counter()
    osm_h = {}
    for i, t, pts in extra():
        p = [FWD.transform(*pt) for pt in pts]
        if excluded(t):
            ban.append((i, Point(p[0]).buffer(30) if len(p) < 3 else Polygon(p).buffer(0)))
            continue
        use = t.get("amenity") if t.get("amenity") in ("parking", "school", "kindergarten", "college", "university") else t.get("leisure")
        if t.get("parking") and not t.get("highway"):
            use = "parking"
        if use in ("parking", "school", "kindergarten", "university", "college", "park", "playground", "pitch", "stadium", "sports_centre", "garden"):
            if len(p) == 1:
                land.append(("reserve", Point(p[0]).buffer(12)))
                continue
            if len(p) > 3 and p[0] == p[-1]:
                land.append((use, Polygon(p).buffer(0)))
        if len(p) == 1 and REG.covers(Point(p[0])):
            props.append([*p[0], t.get("highway", "pole")])
        elif len(p) > 3 and p[0] == p[-1]:
            land.append((t.get("landuse", t.get("natural")), Polygon(p).buffer(0)))
    lu = list(overture("land_use"))
    stats["land_use"] = len(lu)
    for i, t, g in lu:
        if "military" in (t["class"], t["subtype"]):
            ban.append((i, g))
        else:
            land.append((t["class"], g))
    if (DATA / "infrastructure.json").is_file():
        for _, t, g in overture("infrastructure"):
            if t["class"] in ("parking", "parking_space", "motorcycle_parking"):
                land.append(("parking", g) if g.area else ("reserve", g.buffer(3)))
    src = {}
    for k in ["enclosures", "buildings", "roads", "water", "railways", "barriers"]:
        rows = list(osm(k))
        stats[k] = len(rows)
        src[k] = rows
        for i, t, g in rows:
            if excluded(t):
                ban.append((i, g if g.area else g.buffer(10)))
    zone = sh.union_all([g for _, g in ban])
    sh.prepare(zone)
    save(WORK / "military_exclusions" / "log.json", [[i, sh.to_geojson(g)] for i, g in ban])
    stats["excluded"] = len(ban)
    props = [p for p in props if not zone.intersects(Point(*p[:2]))]
    stats["nodes"] = dict(Counter(p[-1] for p in props))
    for k in ["roads", "railways", "barriers", "water"]:
        for ident, t, g in src[k]:
            passage = (
                k == "roads"
                and t.get("highway") == "service"
                and (
                    t.get("tunnel") == "building_passage"
                    or (t.get("covered") == "yes" and t.get("tunnel", "no") == "no")
                )
            )
            if excluded(t) or (
                not passage and (t.get("tunnel", "no") != "no" or t.get("covered") == "yes")
            ):
                counts["hidden"] += 1
                continue
            g = g.intersection(REG).difference(zone)
            bridge = t.get("bridge", "no") != "no"
            width = num(t.get("width"))
            lanes = int(num(t.get("lanes")))
            if k == "water":
                for poly in parts(g):
                    water.append(poly)
                for l in parts(g, LineString):
                    if not width and t.get("waterway") == "river":
                        estimated_rivers.append((len(water), l))
                        water.append(l.buffer(16, quad_segs=3))
                        continue
                    water.append(
                        l.buffer(
                            width
                            or {"river": 16, "stream": 3, "canal": 2}.get(t.get("waterway"), 0.8),
                            quad_segs=3,
                        )
                    )
                continue
            if k == "railways":
                if t.get("railway") != "rail":
                    continue
                typ = "rail"
                width = 3.2
            elif k == "barriers":
                typ = t["barrier"]
                if typ not in ["wall", "fence", "hedge", "retaining_wall", "city_wall", "guard_rail"]:
                    continue
                width = 0.22
            else:
                typ = t["highway"].removesuffix("_link")
                if typ in ("proposed", "construction", "abandoned", "razed"):
                    continue
                counts["width" if width else "lanes" if lanes else "class"] += 1
                width = width or (lanes * 3.15 + 0.6 if lanes else C["widths"].get(typ, 3))
            for l in parts(g, LineString):
                if l.length > 0.12:
                    lines.append((l, typ, round(width, 2), int(bridge), lanes, ident))
    stats["ways"] = dict(counts)
    stats["bridges"] = sum(l[3] for l in lines)
    allov = list(overture("building"))
    stats["overture"] = len(allov)
    for i, d, g in allov:
        for ref in d["sources"]:
            if ref.get("dataset") == "OpenStreetMap":
                osm_h[str(ref["record_id"]).split("@")[0]] = d
    for source, records in [("OSM", src["buildings"]), ("OVT", allov)]:
        for i, t, g in records:
            if excluded(t) or zone.intersects(g):
                counts["rejected"] += 1
                continue
            for idx, p in enumerate(parts(g)):
                if p.area < 1 or not REG.covers(p.representative_point()):
                    continue
                ident = f"B-{C['code']}-{source}-{i}" + (f"-{idx}" if idx else "")
                build.append((p, ident, t, source, i))
    stats["candidates"] = len(build)
    geos = [b[0] for b in build]
    tree = sh.STRtree(geos)
    keep = []
    seen = set()
    match = []
    dup = Counter()
    for j, (p, ident, t, source, i) in enumerate(build):
        skip = False
        for idx in sorted(tree.query(p, predicate="intersects")):
            if idx not in seen:
                continue
            q = geos[idx]
            inter = p.intersection(q).area
            if inter / min(p.area, q.area) > 0.52 or inter / (p.area + q.area - inter) > 0.34:
                if source == "OVT" and build[idx][3] == "OSM":
                    osm_h.setdefault(build[idx][-1], t)
                    if not any(r["dataset"] == "OpenStreetMap" for r in t["sources"]):
                        match.append(p.centroid.distance(q.centroid))
                dup[source] += 1
                skip = True
                break
        if not skip:
            keep.append(j)
            seen.add(j)
    stats.update(
        removed=dict(dup),
        rejected=counts["rejected"],
        independent_pairs=len(match),
        pair_median=round(float(np.median(match)), 2) if match else None,
    )
    records = [build[j] for j in keep]
    # Only constrain inferred river banks. Keep surveyed polygons and the wet
    # centreline intact. Reserve dry ground where the centreline permits it.
    for slot, line in reversed(estimated_rivers):
        band = water[slot]
        cuts = []
        for j in tree.query(band, predicate="dwithin", distance=6):
            if j not in seen:
                continue
            p = build[j][0]
            gap = line.distance(p)
            if gap > 1:
                cuts.append(p.buffer(min(6, gap - 0.9), quad_segs=3))
        if cuts:
            water[slot : slot + 1] = parts(band.difference(sh.union_all(cuts)))
    before = set()
    old_rail = set()
    old_service = Counter()
    baseline = []
    road_tags = {i: t for i, t, g in src["roads"]}
    for l, k, w, bridge, _, idx in lines:
        if bridge or w < 2.6:
            continue
        q = l.buffer(w / 2, cap_style=2)
        for j in tree.query(q, predicate="intersects"):
            if j not in seen:
                continue
            area = q.intersection(geos[j]).area
            if area > 20:
                before.add(build[j][1])
                baseline.append([build[j][1], idx, k, round(area, 3)])
                if k == "rail":
                    old_rail.add(build[j][1])
                if k == "service":
                    old_service[road_tags[idx].get("service", "other")] += 1
    save(WORK / "baseline-conflicts20.json", baseline)
    lines, road_summary, by_way = road_widths(lines, records, road_tags)
    road_summary.update(old_rail20=len(old_rail), old_service20_pairs=dict(old_service))
    groups = defaultdict(set)
    operation = Counter()
    audit_rows = []
    cover = np.load(DATA / "cover.npy")
    predictions, supports, context = infer(records, lines, land, osm_h, cover)
    buildings = []
    hs = Counter()
    types = Counter()
    overlap = Counter()
    conflicts = []
    corridors = [
        (l.buffer(w / 2, cap_style=2), k, i) for l, k, w, b, _, i in lines if not b and w >= 2.6
    ]
    rt = sh.STRtree([r[0] for r in corridors])
    for order, j in enumerate(keep):
        p, ident, t, source, i = build[j]
        prediction = predictions[order]
        seed = zlib.crc32(ident.encode())
        ty = prediction["ty"]
        h = prediction["h"]
        lv = prediction["lv"]
        how = prediction["source"]
        hs[how] += 1
        types[ty] += 1
        hits = set()
        intersections = []
        # Use the same centimetre coordinates as the browser for the impact test, without altering source geometry.
        footprint = sh.transform(p, lambda xy: np.rint(xy * 100) / 100)
        if not footprint.is_valid:
            footprint = sh.make_valid(footprint)
        for k in rt.query(footprint, predicate="intersects"):
            q, key, rid = corridors[k]
            area = q.intersection(footprint).area
            if area > 0:
                hits.add("rail" if key == "rail" else "road")
                conflicts.append([ident, rid, key, round(area, 3)])
                intersections.append((q, key, rid, area))
        options, ground, action = lower_structure(
            footprint, ident, t, ty, h, intersections, supports.get(ident, {}), operation
        )
        for q, k, rid, a in intersections:
            left = q.intersection(ground).area
            if a > 20:
                groups["width20"].add(ident)
                groups[("rail" if k == "rail" else "road") + "20"].add(ident)
                audit_rows.append([ident, rid, by_way[rid], round(a, 3), action, round(left, 3)])
            if left > 20:
                groups["residual20"].add(ident)
                groups[("rail" if k == "rail" else "road") + "Residual20"].add(ident)
            if left > 0:
                groups["groundRail" if k == "rail" else "groundRoad"].add(ident)
        overlap.update(hits)
        shared = []
        ring = list(p.exterior.coords)
        for k in tree.query(p, predicate="dwithin", distance=0.4):
            if k == j or k not in seen:
                continue
            q = geos[k]
            for a, (u, v) in enumerate(zip(ring, ring[1:])):
                if Point((u[0] + v[0]) / 2, (u[1] + v[1]) / 2).distance(q) < 0.45:
                    shared.append(a)
        fronts = [i for i in prediction["row"] if i not in shared]
        if fronts:
            options["fronts"] = fronts
            operation["row_objects"] += 1
            operation["row_edges"] += len(fronts)
        buildings.append(
            (
                p,
                ident,
                ty,
                round(h, 2),
                int(lv),
                seed,
                how,
                sorted(set(shared)),
                options,
            )
        )
    from infill import rows, cut_overhangs
    from arcades import arcades
    stats["setbacks"] = cut_overhangs(buildings, lines)
    infill = rows(buildings, lines, land, water, zone, cover, road_tags)
    buildings.extend(infill)
    arcades(buildings, lines)
    stats["arcades"] = sum("arcade" in b[8] for b in buildings)
    hs.update(b[6] for b in infill)
    types.update(b[2] for b in infill)
    save(WORK / "heights.json", predictions + [
        dict(key=b[1], ty=b[2], h=b[3], lv=b[4], source=b[6], anchor=False) for b in infill
    ])
    stats.update(
        heights=dict(hs),
        types=dict(types),
        intersections=dict(overlap),
        sources=dict(Counter(b[1].split("-")[2] for b in buildings)),
    )
    stats["clearance"] = summary(groups, before, operation, road_summary)
    stats["height_context"] = context
    save(WORK / "clearance20.json", audit_rows)
    save(WORK / "conflicts.json", conflicts)
    dem = T.load(CITY)
    z = dem.heights(*np.meshgrid(np.arange(E, E1 + 1, 20), np.arange(N, N1 + 1, 20)))
    stats.update(
        z=[round(z.min(), 2), round(z.max(), 2)],
        cover={str(k): int((cover == k).sum()) for k in np.unique(cover)},
    )
    tiles = []
    for j in range(H // S):
        for i in range(W // S):
            x = E + i * S
            y = N + j * S
            box = sh.box(x + 60, y + 60, x + 440, y + 440)
            patch = cover[j * 50 : j * 50 + 50, i * 50 : i * 50 + 50]
            hz = z[j * 25 : j * 25 + 26, i * 25 : i * 25 + 26]
            roads = [
                l.intersection(box).length
                for l, k, w, b, *_ in lines
                if w > 3.6 and k != "rail" and not b and box.intersects(l)
            ]
            tiles.append(
                [
                    i,
                    j,
                    int((patch == 50).sum()),
                    int((patch == 40).sum()),
                    int((patch == 10).sum()),
                    round(float(hz.max() - hz.min()), 1),
                    int(sum(roads)),
                ]
            )
    viable = [t for t in tiles if t[-1] > 120]
    # Keep the three sample strata distinct where a county has enough road-bearing cells.
    pilots = []
    for k in (2, 3, 4):
        available = [t for t in viable if t not in pilots] or viable
        if not available:
            raise ValueError(
                "No streets available for the required road samples in the selected extent"
            )
        pilots.append(max(available, key=lambda t: t[k]))
    stats["pilots"] = pilots
    save(WORK / "inventory.json", stats)
    save(WORK / "distribution.json", tiles)
    print(json.dumps(stats, indent=1))
    with open(PREPARED, "wb") as f:
        pickle.dump((buildings, lines, land, water, props, zone, stats), f)


if __name__ == "__main__":
    collect()
