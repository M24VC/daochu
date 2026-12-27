"""Regional priors, constrained street rows, photographic provenance and facade eligibility."""

from common import *
from elevation_inputs import valid_cache
from scipy.ndimage import uniform_filter
from collections import Counter, defaultdict
from shapely import Point, LineString
import math, re


def number(v):
    m = re.match(r"\s*(\d+(?:\.\d+)?)", str(v))
    return float(m.group(1)) if m else 0


def classify(t, p, urban, landuse, template):
    kind = t.get("building") or t.get("class") or t.get("subtype") or "yes"
    if kind in ("train_station", "station", "transportation") or t.get("railway") == "station":
        return "station"
    if kind in ("storage_tank", "silo"):
        return "tank"
    if kind in ("school", "education", "university", "kindergarten") or landuse in (
        "school",
        "kindergarten",
    ):
        return "school"
    if kind in ("religious", "temple", "shrine"):
        return "temple"
    if kind in (
        "civic",
        "hospital",
        "public",
        "government",
        "stadium",
        "office",
        "medical",
        "hotel",
        "mall",
        "supermarket",
        "church",
    ):
        return "public"
    if (
        kind in ("industrial", "warehouse", "factory", "shed", "barn", "manufacture")
        or landuse == "industrial"
        or "廠房" in template
        or template == "sheet_metal_factory"
    ):
        return "factory"
    if not urban and kind in ("yes", "farm", "house") and not template:
        return "farm" if p.area < 650 else "factory"
    return "town"


def eligible_edges(p, roads, street_index, ty, density, template):
    if ty != "town" or p.area <= RULES["rowMinArea"] or density < 0.39:
        return []
    sides = np.diff(sh.get_coordinates(sh.oriented_envelope(p)), axis=0)
    lengths = np.linalg.norm(sides, axis=1)
    # Long narrow roadside blocks, not broad warehouses or detached public buildings.
    supported = any(s in template for s in ("透天", "街屋", "轉角", "gongyu", "toutian", "corner"))
    if not supported and (
        min(lengths) > RULES["rowMaxDepth"]
        or max(lengths) / max(1, min(lengths)) < 1.4
        or p.area > 2650
    ):
        return []
    result = []
    ring = list(p.exterior.coords)
    sgn = 1 if p.exterior.is_ccw else -1
    for e, (a, b) in enumerate(zip(ring, ring[1:])):
        ax, ay = a
        dx, dy = b[0] - ax, b[1] - ay
        L = math.hypot(dx, dy)
        if L < RULES["rowMinFront"]:
            continue
        mid = Point(ax + dx / 2, ay + dy / 2)
        for k in street_index.query(mid, predicate="dwithin", distance=RULES["maxFrontDistance"]):
            l, kind, w, *_ = roads[k]
            s = l.project(mid)
            n = l.interpolate(s)
            u = l.interpolate(max(0, s - 4))
            v = l.interpolate(min(l.length, s + 4))
            if sgn * ((n.x - mid.x) * dy - (n.y - mid.y) * dx) < -L:
                continue
            if abs(dx * (v.x - u.x) + dy * (v.y - u.y)) < 0.86 * L * max(0.01, u.distance(v)):
                continue
            if mid.distance(n) > min(16, w / 2 + 9):
                continue
            if any(Point(ax + dx * t, ay + dy * t).distance(l) > w / 2 + 12 for t in (0.2, 0.8)):
                continue
            result.append(e)
            break
    return result


def infer(records, roads, land, osm_h, cover):
    photos, templates, supports = {}, {}, {}
    landareas = [(k, p) for k, p in land if k in ("industrial", "school", "kindergarten")]
    lt = sh.STRtree([p for _, p in landareas])
    streets = [
        r
        for r in roads
        if r[2] >= 2.5
        and r[1] not in ("rail", "track", "motorway", "footway", "pedestrian", "path")
        and not r[3]
    ]
    st = sh.STRtree([r[0] for r in streets])
    bt = sh.STRtree([r[0] for r in records])
    den = uniform_filter(
        (cover == 50).astype(float), size=2 * (RULES["densityRadius"] // 10) + 1, mode="nearest"
    )
    grids = {k: np.load(DATA / (k + ".npy")) for k in ("ghs", "wsf") if valid_cache(k)}
    data = []
    large = Counter()
    candidates = Counter()
    height_rows = []
    anchors = []
    pairs = set()
    matched = {}
    for j, (p, key, t, source, ident) in enumerate(records):
        pt = p.representative_point()
        x, y = pt.coords[0]
        i = min(W // 10 - 1, int((x - E) // 10))
        v = min(H // 10 - 1, int((y - N) // 10))
        density = float(den[v, i])
        use = next((landareas[k][0] for k in sorted(lt.query(pt, predicate="intersects"))), "")
        tpl = templates.get(key, "")
        ty = classify(t, p, cover[v, i] == 50 or density >= 0.52, use, tpl)
        row = eligible_edges(p, streets, st, ty, density, tpl)
        if not row and ty == "town" and p.area > 650 and not tpl:
            ty = "factory" if t.get("class") in (None, "warehouse") and density < 0.76 else "public"
        if p.area > 300 and source == "OVT":
            large[ty] += 1
        nearest = int(st.nearest(p)) if streets else -1
        near_kind = streets[nearest][1] if nearest >= 0 else ""
        road_score = {
            "primary": 0.7,
            "secondary": 0.58,
            "trunk": 0.6,
            "tertiary": 0.4,
            "residential": 0.18,
            "service": -0.12,
        }.get(near_kind, 0)
        if nearest >= 0 and streets[nearest][0].distance(p) > 25:
            road_score = 0
        ov = t if source == "OVT" else osm_h.get(ident, {})
        oh = number(ov.get("height"))
        ol = number(ov.get("num_floors"))
        h = number(t.get("height")) if source == "OSM" else 0
        lv = number(t.get("building:levels"))
        ref = 0
        ref_name = ""
        unit = RULES["referenceLevel"]
        for kind, grid in grids.items():
            step = 100 if kind == "ghs" else 10
            value = float(
                grid[
                    min(int((y - N) // step), len(grid) - 1),
                    min(int((x - E) // step), grid.shape[1] - 1),
                ]
            )
            if 2 <= value <= 100:
                candidates[kind] += 1
                if not ref:
                    ref = value
                    ref_name = kind
        if key in photos:
            info = photos[key]
            matched[key] = info
            h = info["height"]
            lv = info["levels"]
            how = "photo_lv" if lv else "photo_h"
        elif h:
            how = "osm_h"
        elif lv:
            how = "osm_lv"
            h = lv * unit
        elif oh or ol:
            how = "ov_h" if oh else "ov_lv"
            h = oh or ol * unit
            lv = ol
        else:
            how = ""
        anchor = bool(how)
        anchors.append(anchor)
        level = max(1, round(lv or h / unit)) if anchor else 0
        area_score = float(np.clip(math.log(max(15, p.area) / 105) * 0.29, -0.58, 0.63))
        local = 1.22 + 1.44 * density + area_score + road_score
        prior = {
            "town": local,
            "school": 2.7 + 0.48 * density,
            "farm": 1.18 + 0.34 * density + area_score * 0.43,
            "factory": 1.65 + 0.28 * area_score,
            "tank": 1.75,
            "temple": 2.1,
            "station": 3.3,
            "public": local + 0.38,
        }[ty]
        model = prior if not ref else 0.52 * prior + 0.48 * np.clip(ref / unit, 0.85, 7.5)
        if ty in ("factory", "farm", "tank", "temple"):
            model = min(model, 2.5)
        if not anchor:
            how = (ref_name + "_area") if ref else "context"
        data.append(
            dict(
                key=key,
                ty=ty,
                h=h,
                lv=int(level),
                source=how,
                target=float(level if anchor else model),
                road=nearest,
                density=density,
                row=row,
                ref=ref,
                anchor=anchor,
                road_kind=near_kind,
                group=None,
            )
        )
    # Adjacent objects on the same side of the same road form a continuous row. Give anchors more weight.
    parent = list(range(len(data)))

    def root(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    for j, (p, *_) in enumerate(records):
        r = data[j]
        near = []
        for k in sorted(bt.query(p, predicate="dwithin", distance=24)):
            if k == j:
                continue
            o = data[k]
            q = records[k][0]
            if o["ty"] != r["ty"]:
                continue
            dist = p.distance(q)
            near.append((o["target"], (4 if anchors[k] else 1) / (3 + dist)))
            if (
                k < j
                and r["ty"] == "town"
                and r["road"] >= 0
                and r["road"] == o["road"]
                and dist < 4.5
            ):
                line = streets[r["road"]][0]
                if not LineString([p.representative_point(), q.representative_point()]).crosses(
                    line
                ):
                    parent[root(j)] = root(int(k))
                    pairs.add((int(k), j))
        avg = sum(x * w for x, w in near) / sum(w for x, w in near) if near else r["target"]
        r["smooth"] = 0.65 * r["target"] + 0.35 * avg
        r["near"] = len(near)
    groups = defaultdict(list)
    for j in range(len(data)):
        groups[root(j)].append(j)
    for i, indices in groups.items():
        median = float(np.median([data[j]["smooth"] for j in indices]))
        prior = [data[j]["lv"] for j in indices if anchors[j]]
        if prior:
            median = 0.48 * median + 0.52 * float(np.median(prior))
        for j in indices:
            r = data[j]
            r["group"] = i
            if r["anchor"]:
                continue
            est = (
                r["smooth"]
                if len(indices) == 1
                else median + float(np.clip((r["smooth"] - median) * 0.44, -0.47, 0.47))
            )
            r["lv"] = max(1, round(est))
            r["h"] = round(r["lv"] * unit, 2)
    gaps = [abs(data[j]["lv"] - data[k]["lv"]) for j, k in pairs]
    mix = Counter(r["source"] for r in data)
    save(WORK / "photo-evidence.json", matched)
    save(WORK / "heights.json", data)
    report = dict(
        sources=dict(mix),
        grids=dict(candidates),
        photo_available=len(photos),
        photo_used=len(matched),
        large_OVT=dict(large),
        row_objects=sum(bool(r["row"]) for r in data),
        frontages=sum(len(r["row"]) for r in data),
        pairs=len(pairs),
        gaps=dict(Counter(gaps)),
        both_inferred_over_one=sum(
            not data[j]["anchor"]
            and not data[k]["anchor"]
            and abs(data[j]["lv"] - data[k]["lv"]) > 1
            for j, k in pairs
        ),
        blocks=sum(len(g) > 1 for g in groups.values()),
        context_no_neighbors=sum(r["source"] == "context" and r["near"] == 0 for r in data),
    )
    save(WORK / "height-summary.json", report)
    return data, supports, report
