"""Round 7: extract all 22 city candidate files from the single local Taiwan PBF.

Safety contract:
- read-only: data/raw is never written
- all outputs go to osm_extract/out/<city_id>/<city_id>_<kind>.json
- building: footprint centroid inside exactly one city boundary
- roads/water: full geometry retained when intersecting one or more city boundaries
- no military filtering or extra military labeling
"""
import json
import time
from collections import Counter
from pathlib import Path

import osmium
from pyproj import Geod
from shapely import STRtree
from shapely.geometry import LineString, Polygon
from shapely.ops import polygonize, unary_union
from shapely.validation import make_valid

ROOT = Path(__file__).resolve().parent.parent
import os
os.chdir(ROOT)
PBF = Path("data/osm_taiwan/taiwan-261204.osm.pbf")
AN = ROOT / "osm_extract/analysis"
OUT = ROOT / "osm_extract/out"
OUT.mkdir(parents=True, exist_ok=True)
S = json.loads((AN / "boundary_subset.json").read_text(encoding="utf-8"))
NODES = {int(k): tuple(map(float, v)) for k, v in S["nodes"].items()}
WAYS = {int(k): v for k, v in S["ways"].items()}
RELS = {int(k): v for k, v in S["relations"].items()}
SUMMARY = json.loads((AN / "boundary_summary_v2.json").read_text(encoding="utf-8"))
CITY_NAME = {r["city_id"]: r["name"] for r in SUMMARY}
CITY_IDS = tuple(r["city_id"] for r in SUMMARY)
GEOD = Geod(ellps="WGS84")
KINDS = ("buildings", "roads", "water")

def relation_parts(rel):
    outer, inner = [], []
    for member in rel["members"]:
        if member["type"] != "w" or member["role"] not in ("outer", "inner", ""):
            continue
        way = WAYS.get(member["ref"])
        if not way:
            continue
        coords = [NODES[n] for n in way["nodes"] if n in NODES]
        if len(coords) >= 2:
            (inner if member["role"] == "inner" else outer).append(LineString(coords))
    if not outer:
        return []
    parts = list(polygonize(unary_union(outer)))
    if inner:
        inner_parts = list(polygonize(unary_union(inner)))
        if inner_parts:
            parts = [p.difference(unary_union(inner_parts)) for p in parts]
    result = []
    for part in parts:
        if not part.is_valid:
            part = make_valid(part)
        result.extend([g for g in getattr(part, "geoms", [part]) if g.geom_type == "Polygon" and not g.is_empty])
    return result

BOUNDARY_GEOM = {}
BOUNDARY_PARTS = {}
for city_id in CITY_IDS:
    name = CITY_NAME[city_id]
    rel = next(r for r in RELS.values() if r["tags"].get("name") == name)
    parts = relation_parts(rel)
    BOUNDARY_PARTS[city_id] = parts
    BOUNDARY_GEOM[city_id] = unary_union(parts) if parts else Polygon()
TREE = STRtree([BOUNDARY_GEOM[c] for c in CITY_IDS])
CITY_ORDER = list(CITY_IDS)
UNRESOLVED_CENTROID_OVERLAP = {}

def area_m2(poly):
    a, _ = GEOD.polygon_area_perimeter(poly.exterior.coords.xy[0], poly.exterior.coords.xy[1])
    return abs(a)

def candidate_cities(geom):
    return [CITY_ORDER[i] for i in TREE.query(geom).tolist()]

def exact_intersections(geom):
    return [cid for cid in candidate_cities(geom) if BOUNDARY_GEOM[cid].intersects(geom)]

def centroid_owner(geom, key):
    centroid = geom.centroid
    owners = [cid for cid in candidate_cities(centroid) if BOUNDARY_GEOM[cid].covers(centroid)]
    if len(owners) > 1:
        UNRESOLVED_CENTROID_OVERLAP[key] = owners
        return None
    return owners[0] if owners else None

rel_way_ids = set()
building_rels = {}
water_rels = {}
for relation in osmium.FileProcessor(str(PBF), osmium.osm.RELATION):
    tags = dict(relation.tags)
    if "building" not in tags and tags.get("natural") != "water":
        continue
    members = [{"type": m.type, "ref": m.ref, "role": m.role} for m in relation.members]
    row = {"id": relation.id, "tags": tags, "members": members}
    for member in members:
        if member["type"] == "w":
            rel_way_ids.add(member["ref"])
    if "building" in tags:
        building_rels[relation.id] = row
    if tags.get("natural") == "water":
        water_rels[relation.id] = row
print("relations", len(building_rels), len(water_rels), "member_ways", len(rel_way_ids), flush=True)

by_city = {cid: {kind: [] for kind in KINDS} for cid in CITY_IDS}
member_ways = {}
counts = Counter()
start = time.time()
processor = osmium.FileProcessor(str(PBF))
processor.with_locations()
for obj in processor:
    counts[type(obj).__name__] += 1
    if isinstance(obj, osmium.osm.Node):
        continue
    if isinstance(obj, osmium.osm.Way):
        tags = dict(obj.tags)
        relevant = "building" in tags or "highway" in tags or tags.get("natural") == "water" or "waterway" in tags or obj.id in rel_way_ids
        if not relevant:
            continue
        coords, ids = [], []
        for node_ref in obj.nodes:
            ids.append(node_ref.ref)
            loc = node_ref.location
            if loc.valid():
                coords.append((loc.lon, loc.lat))
        if len(coords) != len(ids) or len(coords) < 2:
            continue
        row = {"id": obj.id, "nodes": ids, "coords": coords, "tags": tags}
        if obj.id in rel_way_ids:
            member_ways[obj.id] = row
        line = LineString(coords)
        if "building" in tags and len(coords) >= 4 and coords[0] == coords[-1]:
            poly = Polygon(coords)
            if not poly.is_valid:
                poly = make_valid(poly)
            if poly.geom_type == "Polygon" and not poly.is_empty:
                owner = centroid_owner(poly, ("way", obj.id))
                if owner:
                    by_city[owner]["buildings"].append({"type": "way", **row})
        if "highway" in tags:
            for cid in exact_intersections(line):
                by_city[cid]["roads"].append({"type": "way", **row})
        if tags.get("natural") == "water" or "waterway" in tags:
            for cid in exact_intersections(line):
                by_city[cid]["water"].append({"type": "way", **row})
        continue
    if isinstance(obj, osmium.osm.Relation):
        rid = obj.id
        if rid not in building_rels and rid not in water_rels:
            continue
        row = building_rels.get(rid) or water_rels[rid]
        outer, inner = [], []
        for member in row["members"]:
            if member["type"] != "w":
                continue
            way = member_ways.get(member["ref"])
            if not way:
                continue
            line = LineString(way["coords"])
            if member["role"] == "inner":
                inner.append(line)
            elif member["role"] in ("outer", ""):
                outer.append(line)
        geom = None
        if outer:
            polygons = list(polygonize(unary_union(outer)))
            if polygons:
                geom = unary_union(polygons)
                if inner:
                    inner_parts = list(polygonize(unary_union(inner)))
                    if inner_parts:
                        geom = geom.difference(unary_union(inner_parts))
                if not geom.is_valid:
                    geom = make_valid(geom)
        if "building" in row["tags"] and geom is not None:
            owner = centroid_owner(geom, ("relation", rid))
            if owner:
                by_city[owner]["buildings"].append({"type": "relation", **row})
        if row["tags"].get("natural") == "water" and geom is not None:
            for cid in exact_intersections(geom):
                by_city[cid]["water"].append({"type": "relation", **row})
print("scan_counts", dict(counts), "seconds", round(time.time() - start, 1), "centroid_overlaps", len(UNRESOLVED_CENTROID_OVERLAP), flush=True)

def bounds(coords):
    return {"minlat": min(c[1] for c in coords), "minlon": min(c[0] for c in coords), "maxlat": max(c[1] for c in coords), "maxlon": max(c[0] for c in coords)}

def geom_json(coords):
    return [{"lat": c[1], "lon": c[0]} for c in coords]

def serialize_way(e):
    coords = e["coords"]
    return {"type": "way", "id": e["id"], "bounds": bounds(coords), "nodes": e["nodes"], "geometry": geom_json(coords), "tags": e["tags"]}

def serialize_member(member):
    out = {"type": {"n": "node", "w": "way", "r": "relation"}[member["type"]], "ref": member["ref"], "role": member["role"]}
    if member["type"] == "w" and member["ref"] in member_ways:
        out["geometry"] = geom_json(member_ways[member["ref"]]["coords"])
    elif member["type"] == "n" and member["ref"] in NODES:
        lon, lat = NODES[member["ref"]]
        out.update({"lat": lat, "lon": lon})
    return out

def serialize_relation(row):
    members = [serialize_member(member) for member in row["members"]]
    coords = [(g["lon"], g["lat"]) for member in members for g in member.get("geometry", [])]
    return {"type": "relation", "id": row["id"], "bounds": bounds(coords) if coords else None, "members": members, "tags": row["tags"]}

def serialize_boundary_relation(row):
    """Serialize an administrative relation with way/node member geometry from the boundary subset."""
    members = []
    coords = []
    for member in row["members"]:
        out = {"type": {"n": "node", "w": "way", "r": "relation"}[member["type"]], "ref": member["ref"], "role": member["role"]}
        if member["type"] == "w":
            way = WAYS.get(member["ref"])
            if way:
                member_coords = [NODES[n] for n in way["nodes"] if n in NODES]
                if len(member_coords) >= 2:
                    out["geometry"] = geom_json(member_coords)
                    coords.extend(member_coords)
        elif member["type"] == "n" and member["ref"] in NODES:
            lon, lat = NODES[member["ref"]]
            out.update({"lat": lat, "lon": lon})
            coords.append((lon, lat))
        members.append(out)
    return {"type": "relation", "id": row["id"], "bounds": bounds(coords) if coords else None, "members": members, "tags": row["tags"]}

inventory = []
for city_id in CITY_IDS:
    city_dir = OUT / city_id
    city_dir.mkdir(parents=True, exist_ok=True)
    for kind in KINDS:
        elements = [serialize_way(e) for e in by_city[city_id][kind] if e["type"] == "way"]
        elements += [serialize_relation(e) for e in by_city[city_id][kind] if e["type"] == "relation"]
        elements.sort(key=lambda e: (e["type"], e["id"]))
        path = city_dir / f"{city_id}_{kind}.json"
        path.write_text(json.dumps({"elements": elements}, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
        inventory.append({"city": city_id, "kind": kind, "elements": len(elements), "bytes": path.stat().st_size})
        print("wrote", city_id, kind, len(elements), path.stat().st_size, flush=True)
    name = CITY_NAME[city_id]
    rel = next(r for r in RELS.values() if r["tags"].get("name") == name)
    boundary = serialize_boundary_relation(rel)
    path = city_dir / f"{city_id}_boundary.json"
    path.write_text(json.dumps({"elements": [boundary]}, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    inventory.append({"city": city_id, "kind": "boundary", "elements": 1, "bytes": path.stat().st_size})
    meta = {
        "city": city_id, "area": name,
        "source": "Geofabrik taiwan-261204.osm.pbf; © OpenStreetMap contributors, ODbL",
        "source_page": "https://download.geofabrik.de/asia/taiwan.html",
        "source_snapshot": "2026-12-04T23:39:15Z",
        "buildings": len(by_city[city_id]["buildings"]),
        "roads": len(by_city[city_id]["roads"]),
        "water": len(by_city[city_id]["water"]),
        "boundary": 1,
        "method_buildings": "way/relation geometry centroid inside single county polygon",
        "method_roads": "way intersects county polygon; full way retained, not clipped",
        "method_water": "way/relation intersects county polygon; full geometry retained, not clipped",
        "boundary_parts": len(BOUNDARY_PARTS[city_id]),
        "boundary_area_km2": round(sum(area_m2(p) for p in BOUNDARY_PARTS[city_id]) / 1e6, 3),
        "boundary_complete": next(r["complete"] for r in SUMMARY if r["city_id"] == city_id),
        "boundary_missing_ways": next(r["missing_boundary_ways"] for r in SUMMARY if r["city_id"] == city_id),
    }
    (city_dir / f"{city_id}_meta.json").write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")

state = {
    "scope": "round7 all-city PBF extraction to osm_extract/out only",
    "cities": len(CITY_IDS),
    "files": len(inventory),
    "inventory": inventory,
    "centroid_overlaps": [{"type": k[0], "id": k[1], "owners": v} for k, v in sorted(UNRESOLVED_CENTROID_OVERLAP.items())],
    "counts": dict(counts),
    "seconds": round(time.time() - start, 1),
}
(AN / "round7_extraction_state.json").write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")
(OUT / "file_inventory_all.json").write_text(json.dumps(inventory, ensure_ascii=False, indent=2), encoding="utf-8")
print("DONE", len(inventory), "centroid_overlaps", len(UNRESOLVED_CENTROID_OVERLAP), flush=True)
