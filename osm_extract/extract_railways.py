"""Extract the fifth OSM layer (railways) without touching the existing four layers.

Scope:
- Nodes/ways with railway in the explicitly approved value set.
- public_transport=platform exactly as requested.
- Relations carrying a railway tag, including route=railway line relations.

Assignment:
- Nodes: point covered by a county boundary (duplicates recorded, not forced).
- Ways: full geometry retained in every county boundary it intersects.
- Relations: included in counties whose boundaries intersect direct member
  geometry or recursively referenced railway relation geometry.
"""
from __future__ import annotations

import hashlib
import json
import math
import os
import time
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path

import osmium
from shapely import STRtree
from shapely.geometry import LineString, Point, shape

ROOT = Path(__file__).resolve().parent.parent
os.chdir(ROOT)
# pyosmium on Windows cannot open an absolute path containing non-ASCII characters.
# A relative path from the project root is the proven compatible form.
PBF = Path("data/osm_taiwan/taiwan-261204.osm.pbf")
AN = ROOT / "osm_extract/analysis"
OUT = ROOT / "osm_extract/out"
BOUNDARY_GEOJSON = AN / "county_boundaries.geojson"
START = time.time()

ALLOWED_RAILWAY_VALUES = {
    "rail", "light_rail", "subway", "narrow_gauge", "abandoned", "disused",
    "platform", "station", "halt", "level_crossing", "crossing", "buffer_stop",
}
SUPPLEMENTAL_PUBLIC_TRANSPORT_VALUES = set()
REQUIRED_PUBLIC_TRANSPORT_VALUES = {"platform"}
EXISTING_KINDS = ("buildings", "roads", "water", "boundary")
TYPE_ORDER = {"node": 0, "way": 1, "relation": 2}


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def write_json(path: Path, value) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding="utf-8")


def compact_json(path: Path, value) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")


def bounds(coords):
    return {
        "minlat": min(c[1] for c in coords),
        "minlon": min(c[0] for c in coords),
        "maxlat": max(c[1] for c in coords),
        "maxlon": max(c[0] for c in coords),
    }


def geom_json(coords):
    return [{"lat": c[1], "lon": c[0]} for c in coords]


def is_truthy_tag(value) -> bool:
    return value is not None and str(value).strip().lower() not in {"", "no", "false", "0"}

# Snapshot the 88 existing four-layer files before any extraction output is written.
existing_files = []
for city_dir in sorted(OUT.iterdir()):
    if not city_dir.is_dir():
        continue
    for kind in EXISTING_KINDS:
        path = city_dir / f"{city_dir.name}_{kind}.json"
        if path.exists():
            st = path.stat()
            existing_files.append({
                "path": str(path.relative_to(ROOT)).replace("\\", "/"),
                "bytes": st.st_size,
                "last_write_time_utc": datetime.fromtimestamp(st.st_mtime).astimezone().isoformat(timespec="seconds"),
                "sha256": sha256_file(path),
            })
write_json(AN / "railway_preexisting_four_layer_hashes.json", {
    "scope": "hash snapshot before railway extraction; used to prove existing four layers unchanged",
    "pbf": str(PBF).replace("\\", "/"),
    "files": len(existing_files),
    "rows": existing_files,
})
print("snapshot existing four-layer files", len(existing_files), flush=True)

# Load validated county polygons produced by the earlier independent GeoJSON audit.
boundary_doc = json.loads(BOUNDARY_GEOJSON.read_text(encoding="utf-8"))
BOUNDARIES = {}
CITY_NAMES = {}
for feature in boundary_doc["features"]:
    props = feature["properties"]
    city_id = props["city_id"]
    BOUNDARIES[city_id] = shape(feature["geometry"])
    CITY_NAMES[city_id] = props["name"]
CITY_IDS = tuple(BOUNDARIES)
TREE = STRtree([BOUNDARIES[c] for c in CITY_IDS])
TREE_CITIES = list(CITY_IDS)

# First, inspect only relations carrying a railway tag. This is strict and avoids
# expanding to unrelated route=train service relations that do not carry railway.
relations = {}
member_node_ids = set()
member_way_ids = set()
relation_member_relation_ids = set()
for rel in (osmium.FileProcessor(str(PBF))
            .with_filter(osmium.filter.EntityFilter(osmium.osm.RELATION))
            .with_filter(osmium.filter.KeyFilter("railway"))):
    tags = dict(rel.tags)
    members = [
        {"type": m.type, "ref": m.ref, "role": m.role}
        for m in rel.members
    ]
    relations[rel.id] = {"id": rel.id, "tags": tags, "members": members}
    for member in members:
        if member["type"] == "n":
            member_node_ids.add(member["ref"])
        elif member["type"] == "w":
            member_way_ids.add(member["ref"])
        elif member["type"] == "r":
            relation_member_relation_ids.add(member["ref"])
print("railway relations", len(relations), "member nodes", len(member_node_ids),
      "member ways", len(member_way_ids), "child relations", len(relation_member_relation_ids), flush=True)

direct_nodes = {}
member_node_coords = {}
direct_ways = {}
member_ways = {}
scan_counts = Counter()

def store_node(obj, direct: bool):
    tags = dict(obj.tags)
    loc = obj.location
    if not loc.valid():
        return
    coord = (loc.lon, loc.lat)
    if obj.id in member_node_ids:
        member_node_coords[obj.id] = coord
    if direct:
        direct_nodes[obj.id] = {"id": obj.id, "coord": coord, "tags": tags}

def store_way(obj, direct: bool):
    tags = dict(obj.tags)
    ids, coords = [], []
    for node_ref in obj.nodes:
        loc = node_ref.location
        if loc.valid():
            ids.append(node_ref.ref)
            coords.append((loc.lon, loc.lat))
    if len(coords) != len(list(obj.nodes)) or len(coords) < 2:
        scan_counts["invalid_way_geometry"] += 1
        return
    row = {"id": obj.id, "nodes": ids, "coords": coords, "tags": tags}
    if obj.id in member_way_ids:
        member_ways[obj.id] = row
    if direct:
        direct_ways[obj.id] = row

# Railway-key filtered pass: only explicitly allowed values become standalone output.
fp = osmium.FileProcessor(str(PBF))
fp.with_locations()
fp.with_filter(osmium.filter.EntityFilter(osmium.osm.NODE | osmium.osm.WAY))
fp.with_filter(osmium.filter.KeyFilter("railway"))
for obj in fp:
    tags = dict(obj.tags)
    direct = tags.get("railway") in ALLOWED_RAILWAY_VALUES
    if isinstance(obj, osmium.osm.Node):
        scan_counts["railway_key_nodes_scanned"] += 1
        store_node(obj, direct)
    else:
        scan_counts["railway_key_ways_scanned"] += 1
        store_way(obj, direct)
print("railway-key pass done", round(time.time() - START, 1), flush=True)

# public_transport pass: only the explicitly requested platform value.
fp = osmium.FileProcessor(str(PBF))
fp.with_locations()
fp.with_filter(osmium.filter.EntityFilter(osmium.osm.NODE | osmium.osm.WAY))
fp.with_filter(osmium.filter.KeyFilter("public_transport"))
for obj in fp:
    tags = dict(obj.tags)
    value = tags.get("public_transport")
    direct = value in REQUIRED_PUBLIC_TRANSPORT_VALUES
    if isinstance(obj, osmium.osm.Node):
        scan_counts["public_transport_nodes_scanned"] += 1
        store_node(obj, direct)
    else:
        scan_counts["public_transport_ways_scanned"] += 1
        store_way(obj, direct)
print("public_transport pass done", round(time.time() - START, 1), flush=True)

# Resolve every relation member id so relation serializations have complete member geometry.
all_member_ids = member_node_ids | member_way_ids
if all_member_ids:
    fp = osmium.FileProcessor(str(PBF))
    fp.with_locations()
    fp.with_filter(osmium.filter.EntityFilter(osmium.osm.NODE | osmium.osm.WAY))
    fp.with_filter(osmium.filter.IdFilter(all_member_ids))
    for obj in fp:
        if isinstance(obj, osmium.osm.Node):
            store_node(obj, False)
        else:
            store_way(obj, False)
print("relation-member pass done", round(time.time() - START, 1), flush=True)

missing_member_nodes = sorted(member_node_ids - set(member_node_coords))
missing_member_ways = sorted(member_way_ids - set(member_ways))
missing_child_relations = sorted(relation_member_relation_ids - set(relations))

# Assign point nodes. A point on a shared boundary is retained in every covering
# county and recorded as an overlap rather than silently dropped.
node_owners = {}
node_overlaps = {}
node_unassigned = []
for node_id, row in direct_nodes.items():
    point = Point(row["coord"])
    owners = [TREE_CITIES[i] for i in TREE.query(point).tolist() if BOUNDARIES[TREE_CITIES[i]].covers(point)]
    if not owners:
        node_unassigned.append(node_id)
        continue
    if len(owners) > 1:
        node_overlaps[str(node_id)] = owners
    for city_id in owners:
        node_owners.setdefault(city_id, []).append(node_id)

# Assign full way geometry to every county boundary it intersects.
way_owners = {}
city_way_ids = defaultdict(list)
way_unassigned = []
invalid_direct_ways = []
for way_id, row in direct_ways.items():
    line = LineString(row["coords"])
    if line.is_empty or not math.isfinite(line.bounds[0]):
        invalid_direct_ways.append(way_id)
        continue
    owners = []
    for city_id in TREE_CITIES:
        if BOUNDARIES[city_id].intersects(line):
            owners.append(city_id)
    if not owners:
        way_unassigned.append(way_id)
        continue
    way_owners[way_id] = owners
    for city_id in owners:
        city_way_ids[city_id].append(way_id)

# Resolve relation membership recursively. Geometry of child railway relations is
# considered for assignment, but member relations are serialized exactly like the
# existing schema: type/ref/role only.
relation_city_cache = {}
relation_visit_stack = set()

def relation_cities(relation_id):
    if relation_id in relation_city_cache:
        return relation_city_cache[relation_id]
    if relation_id in relation_visit_stack:
        return set()
    row = relations.get(relation_id)
    if row is None:
        relation_city_cache[relation_id] = set()
        return set()
    relation_visit_stack.add(relation_id)
    cities = set()
    for member in row["members"]:
        if member["type"] == "n":
            coord = member_node_coords.get(member["ref"])
            if coord is None:
                continue
            point = Point(coord)
            for city_id in TREE_CITIES:
                if BOUNDARIES[city_id].covers(point):
                    cities.add(city_id)
        elif member["type"] == "w":
            way = member_ways.get(member["ref"])
            if way is None:
                continue
            line = LineString(way["coords"])
            for city_id in TREE_CITIES:
                if BOUNDARIES[city_id].intersects(line):
                    cities.add(city_id)
        elif member["type"] == "r":
            cities.update(relation_cities(member["ref"]))
    relation_visit_stack.remove(relation_id)
    relation_city_cache[relation_id] = cities
    return cities

relation_owners = defaultdict(list)
unassigned_relations = []
for relation_id in sorted(relations):
    cities = sorted(relation_cities(relation_id))
    if not cities:
        unassigned_relations.append(relation_id)
    for city_id in cities:
        relation_owners[city_id].append(relation_id)

# Serialize Overpass-compatible elements while preserving every OSM tag unchanged.
def serialize_node(node_id):
    row = direct_nodes[node_id]
    lon, lat = row["coord"]
    return {"type": "node", "id": node_id, "lat": lat, "lon": lon, "tags": row["tags"]}


def serialize_way(way_id):
    row = direct_ways[way_id]
    return {
        "type": "way", "id": way_id, "bounds": bounds(row["coords"]),
        "nodes": row["nodes"], "geometry": geom_json(row["coords"]), "tags": row["tags"],
    }


def serialize_member(member):
    type_code = {"n": "node", "w": "way", "r": "relation"}[member["type"]]
    out = {"type": type_code, "ref": member["ref"], "role": member["role"]}
    if member["type"] == "w" and member["ref"] in member_ways:
        way = member_ways[member["ref"]]
        out["geometry"] = geom_json(way["coords"])
    elif member["type"] == "n" and member["ref"] in member_node_coords:
        lon, lat = member_node_coords[member["ref"]]
        out.update({"lat": lat, "lon": lon})
    return out


def serialize_relation(relation_id):
    row = relations[relation_id]
    members = [serialize_member(member) for member in row["members"]]
    coords = [(g["lon"], g["lat"]) for member in members for g in member.get("geometry", [])]
    coords += [(member["lon"], member["lat"]) for member in members if "lon" in member and "lat" in member]
    return {
        "type": "relation", "id": relation_id,
        "bounds": bounds(coords) if coords else None,
        "members": members, "tags": row["tags"],
    }

inventory = []
city_stats = {}
tag_stats = Counter()
source_type_stats = Counter()
for city_id in CITY_IDS:
    elements = [serialize_node(node_id) for node_id in sorted(node_owners.get(city_id, []))]
    elements += [serialize_way(way_id) for way_id in sorted(city_way_ids.get(city_id, []))]
    elements += [serialize_relation(relation_id) for relation_id in sorted(relation_owners.get(city_id, []))]
    elements.sort(key=lambda e: (TYPE_ORDER[e["type"]], e["id"]))
    path = OUT / city_id / f"{city_id}_railways.json"
    compact_json(path, {"elements": elements})
    counts = Counter(e["type"] for e in elements)
    bridges = sum(1 for e in elements if e["type"] == "way" and is_truthy_tag(e["tags"].get("bridge")))
    tunnels = sum(1 for e in elements if e["type"] == "way" and is_truthy_tag(e["tags"].get("tunnel")))
    for element in elements:
        if element["type"] == "node":
            source_type_stats["node"] += 1
            if element["tags"].get("railway") in ALLOWED_RAILWAY_VALUES:
                tag_stats[f"railway={element['tags']['railway']}"] += 1
            if element["tags"].get("public_transport") == "platform":
                tag_stats["public_transport=platform"] += 1
        elif element["type"] == "way":
            source_type_stats["way"] += 1
            if element["tags"].get("railway") in ALLOWED_RAILWAY_VALUES:
                tag_stats[f"railway={element['tags']['railway']}"] += 1
            if element["tags"].get("public_transport") == "platform":
                tag_stats["public_transport=platform"] += 1
        else:
            source_type_stats["relation"] += 1
            tag_stats[f"relation:railway={element['tags'].get('railway')}"] += 1
    city_stats[city_id] = {
        "name": CITY_NAMES[city_id],
        "nodes": counts["node"],
        "ways": counts["way"],
        "relations": counts["relation"],
        "elements": len(elements),
        "bridge_way_segments": bridges,
        "tunnel_way_segments": tunnels,
        "bytes": path.stat().st_size,
        "sha256": sha256_file(path),
    }
    inventory.append({
        "city": city_id,
        "name": CITY_NAMES[city_id],
        "kind": "railways",
        "nodes": counts["node"],
        "ways": counts["way"],
        "relations": counts["relation"],
        "elements": len(elements),
        "bytes": path.stat().st_size,
        "path": str(path.relative_to(ROOT)).replace("\\", "/"),
        "sha256": city_stats[city_id]["sha256"],
    })
    print("wrote", city_id, "railways", len(elements), path.stat().st_size, flush=True)

write_json(OUT / "railway_inventory.json", inventory)
state = {
    "scope": "round 8 railway extension; fifth OSM layer only",
    "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
    "pbf": str(PBF).replace("\\", "/"),
    "pbf_bytes": PBF.stat().st_size,
    "pbf_sha256": sha256_file(PBF),
    "source": "Geofabrik taiwan-261204.osm.pbf; 穢 OpenStreetMap contributors, ODbL",
    "data_raw_written": False,
    "existing_four_layer_files_modified_by_extractor": False,
    "selection": {
        "railway_values": sorted(ALLOWED_RAILWAY_VALUES),
        "public_transport_required": sorted(REQUIRED_PUBLIC_TRANSPORT_VALUES),
        "public_transport_supplemental": [],
        "building_supplemental": [],
        "relation_rule": "relation itself carries a railway tag (all values)",
    },
    "assignment": {
        "nodes": "point covered by county boundary; retained in more than one county if exactly on a shared boundary",
        "ways": "full way geometry retained in every county boundary it intersects; not clipped",
        "relations": "included where direct or recursively referenced member geometry intersects county boundary",
    },
    "unique_source": {
        "direct_nodes": len(direct_nodes),
        "direct_ways": len(direct_ways),
        "railway_relations": len(relations),
    },
    "member_geometry": {
        "member_nodes": len(member_node_ids),
        "member_node_geometry_found": len(member_node_coords),
        "missing_member_nodes": missing_member_nodes,
        "member_ways": len(member_way_ids),
        "member_way_geometry_found": len(member_ways),
        "missing_member_ways": missing_member_ways,
        "member_child_relations": len(relation_member_relation_ids),
        "missing_child_relations": missing_child_relations,
    },
    "unassigned": {
        "nodes": node_unassigned,
        "ways": way_unassigned,
        "relations": unassigned_relations,
        "invalid_direct_ways": invalid_direct_ways,
    },
    "node_boundary_overlaps": node_overlaps,
    "scan_counts": dict(scan_counts),
    "cities": city_stats,
    "output_type_entry_counts": dict(source_type_stats),
    "output_tag_entry_counts": dict(sorted(tag_stats.items())),
    "totals": {
        "cities": len(city_stats),
        "nodes": sum(v["nodes"] for v in city_stats.values()),
        "ways": sum(v["ways"] for v in city_stats.values()),
        "relations": sum(v["relations"] for v in city_stats.values()),
        "elements": sum(v["elements"] for v in city_stats.values()),
        "bytes": sum(v["bytes"] for v in city_stats.values()),
        "bridge_way_segments": sum(v["bridge_way_segments"] for v in city_stats.values()),
        "tunnel_way_segments": sum(v["tunnel_way_segments"] for v in city_stats.values()),
    },
    "seconds": round(time.time() - START, 1),
}
write_json(AN / "railway_extraction_state.json", state)
print("DONE", json.dumps(state["totals"], ensure_ascii=False), "seconds", state["seconds"], flush=True)
