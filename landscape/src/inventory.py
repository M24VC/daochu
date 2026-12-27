from common import *
from extras import extra, excluded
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
    counts = Counter()
    osm_h = {}
    for i, t, pts in extra():
        p = [FWD.transform(*pt) for pt in pts]
        if excluded(t):
            ban.append((i, Point(p[0]).buffer(30) if len(p) < 3 else Polygon(p).buffer(0)))
            continue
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
            if excluded(t) or t.get("tunnel", "no") != "no" or t.get("covered") == "yes":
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
                if typ not in ["wall", "fence", "retaining_wall", "city_wall", "guard_rail"]:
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
    for source, records in [("osm", src["buildings"]), ("ov", allov)]:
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
                if source == "ov" and build[idx][3] == "osm":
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
    ghs = np.load(DATA / "ghs.npy") if (DATA / "ghs.npy").exists() else None
    cover = np.load(DATA / "cover.npy")
    buildings = []
    hs = Counter()
    types = Counter()
    overlap = Counter()
    conflicts = []
    corridors = [
        (l.buffer(w / 2, cap_style=2), k, i) for l, k, w, b, _, i in lines if not b and w >= 2.6
    ]
    rt = sh.STRtree([r[0] for r in corridors])
    for j in keep:
        p, ident, t, source, i = build[j]
        x, y = p.representative_point().coords[0]
        seed = zlib.crc32(ident.encode())
        ov = t if source == "ov" else osm_h.get(i, {})
        urban = (
            cover[min(H // 10 - 1, int((y - N) / 10)), min(W // 10 - 1, int((x - E) / 10))] == 50
        )
        kind = t.get("building") or t.get("class") or t.get("subtype") or "yes"
        if kind in ["storage_tank", "silo"]:
            ty = "tank"
        elif kind in ["school", "education", "university", "kindergarten"]:
            ty = "school"
        elif kind in ["religious", "temple", "shrine"]:
            ty = "temple"
        elif kind in ["warehouse", "industrial", "factory", "shed", "barn"] or (
            kind == "yes" and p.area > 650
        ):
            ty = "factory"
        elif not urban and kind in ["yes", "farm", "house"]:
            ty = "farm"
        else:
            ty = "town"
        h = num(t.get("height")) if source == "osm" else 0
        lv = num(t.get("building:levels"))
        oh = num(ov.get("height"))
        ol = num(ov.get("num_floors"))
        if h:
            how = "osm_h"
        elif lv:
            h = lv * 3.25
            how = "osm_lv"
        elif oh or ol:
            h = oh or ol * 3.25
            how = "ov_h" if oh else "ov_lv"
        elif ghs is not None and 2 <= ghs[int((y - N) / 100), int((x - E) / 100)] <= 80:
            h = float(ghs[int((y - N) / 100), int((x - E) / 100)])
            how = "ghs_area"
        else:
            lv = {
                "school": 3,
                "factory": 2,
                "tank": 2,
                "farm": 1 + seed % 2,
                "temple": 2,
                "town": (2 + seed % 3 if p.area > 56 else 1 + seed % 2),
            }[ty]
            h = lv * 3.25
            how = "type"
        hs[how] += 1
        types[ty] += 1
        hits = set()
        for k in rt.query(p, predicate="intersects"):
            q, key, rid = corridors[k]
            area = q.intersection(p).area
            if area > 0:
                hits.add("rail" if key == "rail" else "road")
                conflicts.append([ident, rid, key, round(area, 3)])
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
        buildings.append(
            (
                p,
                ident,
                ty,
                round(h, 2),
                int(lv or ol or max(1, round(h / 3.25))),
                seed,
                how,
                sorted(set(shared)),
            )
        )
    stats.update(
        heights=dict(hs),
        types=dict(types),
        intersections=dict(overlap),
        sources=dict(Counter(b[1].split("-")[2] for b in buildings)),
    )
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
