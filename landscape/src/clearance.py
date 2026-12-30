"""Preserve every centreline and upper outline. Only grade-level walls may be recessed."""

from common import *
from collections import Counter, defaultdict
from shapely import Point, LineString
import math


def road_widths(lines, records, tags):
    polygons = [r[0] for r in records]
    tree = sh.STRtree(polygons)
    changed = []
    result = []
    service = Counter()
    impact = Counter()
    before = set()
    source_by_id = {}
    for l, k, w, b, lanes, idx in lines:
        t = tags.get(idx, {})
        nw = w
        key = ""
        if k == "service":
            key = (
                "passage"
                if t.get("tunnel") == "building_passage" or t.get("covered") == "yes"
                else t.get("service", "other")
            )
            service[key] += 1
        if k != "rail" and w >= 2.6 and not b:
            q = l.buffer(w / 2, cap_style=2)
            hits = tree.query(q, predicate="intersects")
            for j in hits:
                if q.intersection(polygons[j]).area > 20:
                    before.add(records[j][1])
                    impact[key or k] += 1
            if not t.get("width") and not lanes and k in RULES["minWidths"]:
                candidate = (
                    RULES["serviceWidths"].get(key, 3.3)
                    if k == "service"
                    else RULES["widths"].get(k, w)
                )
                nw = min(w, candidate)
                # Where a surveyed outline narrows the corridor, keep class-specific floors.
                if len(hits):
                    clear = min(l.distance(polygons[j]) for j in hits) * 2 - 0.2
                    nw = min(nw, max(RULES["minWidths"][k], round(clear, 2)))
        if nw != w:
            changed.append([idx, k, key, w, nw])
        source_by_id[idx] = key or k
        result.append((l, k, nw, b, lanes, idx))
    save(WORK / "road-widths.json", changed)
    return (
        result,
        dict(
            changed=len(changed),
            service=dict(service),
            service_or_road_before=dict(impact),
            old_road20=len(before),
        ),
        source_by_id,
    )


def lower_structure(p, ident, t, ty, h, intersections, support, stats):
    # A raised station is selected from semantics and intersecting rail lines, never an ID.
    rail = [q for q, k, idx, a in intersections if k == "rail" and a > 0]
    streets = [q for q, k, idx, a in intersections if k != "rail" and a > 0]
    big = any(a > 20 for q, k, idx, a in intersections)
    codes = {}
    # A mapped level or clearance takes precedence. Without either, require
    # a rail station with a through-track, not just a platform or a touching buffer.
    part = t.get('building:part') or t.get('building')
    def metres(key):
        try: return float(str(t.get(key,0)).rstrip(' m'))
        except ValueError: return 0
    level,minimum = metres('layer'),metres('min_height')
    crossing = part=='train_station' and 'layer' not in t and any(
        sh.get_num_geometries(p.difference(q))>1 for q in rail)
    if rail and part not in ('roof','canopy') and (level>0 or minimum>0 or crossing) and (
        ty == "station"
        or t.get("railway") == "station"
        or t.get("building") in ("train_station", "station")
    ):
        soffit = float(support.get("soffit_m", 0))
        cuts = sh.union_all(rail + streets).buffer(0.65)
        # Keep supports off all rail and street envelopes. Sample the boundary of the supported deck.
        inset = p.buffer(-1.25)
        piers = []
        for q in sh.get_parts(inset):
            if q.is_empty or not hasattr(q, "exterior"):
                continue
            for d in np.arange(0, q.exterior.length, 9):
                pt = q.exterior.interpolate(d)
                if not cuts.intersects(pt) and all(pt.distance(p0) > 5 for p0 in piers):
                    piers.append(pt)
        codes.update(
            deck=round(soffit, 2),
            clear=minimum or RULES["stationClearance"],
            piers=[[round(p0.x, 2), round(p0.y, 2)] for p0 in piers],
        )
        stats["elevated"] += 1
        return codes, sh.Polygon(), "elevated"
    if not streets:
        return {}, p, "rail_or_protected" if big else "edge"
    if ty in ("temple", "station"):
        return {}, p, "rail_or_protected"
    # Do not create unsubstantiated viaducts through whole buildings. Shallow overlaps may be an arcade.
    cut = sh.union_all(streets)
    at_grade = p.difference(cut.buffer(0.15, join_style=2))
    # Exclude even shallow lane incursions at ground level. Keep the surveyed upper ring and ID.
    at_grade = sh.set_precision(at_grade, 0.01)
    pieces = [v for v in sh.get_parts(at_grade) if isinstance(v, sh.Polygon) and v.area >= 1.0]
    if not pieces:
        return {}, p, "deep_overlap"
    at_grade = sh.union_all(pieces)
    # Small canopies and service tanks may rest on a narrow pedestal. A full upper outline is retained.
    if at_grade.area < p.area * 0.25 and p.area >= 20:
        return {}, p, "deep_overlap"

    def encode(ring):
        return [[round(x, 2), round(y, 2)] for x, y in list(ring.coords)[:-1]]

    codes.update(
        ground=[encode(ring) for piece in pieces for ring in [piece.exterior, *piece.interiors]],
        islands=[1 + len(piece.interiors) for piece in pieces],
        clear=min(RULES["roadClearance"], max(2.45, round(h * 0.55, 2))),
    )
    stats["recessed"] += 1
    return codes, at_grade, "recessed"


def summary(hits, before, stats, road_summary):
    for key, items in hits.items():
        road_summary[key] = len(items)
    road_summary.update(stats)
    road_summary["old20"] = len(before)
    save(WORK / "road-summary.json", road_summary)
    return road_summary
