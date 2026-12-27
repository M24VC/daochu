"""Extract sixth-layer barriers and enclosure polygons from the existing PBF.

Safety contract:
- existing files under osm_extract/out are hashed before extraction and must stay unchanged
- only new <city>_barriers.json and <city>_enclosures.json files are written per city
- all OSM tags are retained unchanged
- barriers: every node/way carrying a barrier tag
- enclosures: closed matching ways and matching multipolygon/boundary relations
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
from shapely.geometry import LineString, Point, Polygon, shape
from shapely.ops import polygonize, unary_union
from shapely.validation import make_valid

ROOT = Path(__file__).resolve().parent.parent
os.chdir(ROOT)
PBF = Path("data/osm_taiwan/taiwan-261204.osm.pbf")
AN = ROOT / "osm_extract/analysis"
OUT = ROOT / "osm_extract/out"
BOUNDARY_GEOJSON = AN / "county_boundaries.geojson"
START = time.time()

ENCLOSURE_AMENITIES = {
    "school", "college", "university", "kindergarten", "hospital", "place_of_worship", "prison",
}
ENCLOSURE_LANDUSES = {"military", "industrial", "cemetery", "construction"}
ENCLOSURE_LEISURES = {"park", "pitch", "stadium"}
ENCLOSURE_KEYS = ("amenity", "office", "landuse", "leisure", "military", "power")
TYPE_ORDER = {"node": 0, "way": 1, "relation": 2}


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def write_json(path: Path, value, compact=False):
    path.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(value, ensure_ascii=False, separators=(",", ":") if compact else None,
                      indent=None if compact else 2)
    path.write_text(text, encoding="utf-8")


def bounds(coords):
    return {
        "minlat": min(c[1] for c in coords),
        "minlon": min(c[0] for c in coords),
        "maxlat": max(c[1] for c in coords),
        "maxlon": max(c[0] for c in coords),
    }


def geom_json(coords):
    return [{"lat": c[1], "lon": c[0]} for c in coords]


def matches_enclosure(tags):
    return (
        tags.get("amenity") in ENCLOSURE_AMENITIES
        or tags.get("office") == "government"
        or tags.get("landuse") in ENCLOSURE_LANDUSES
        or tags.get("leisure") in ENCLOSURE_LEISURES
        or "military" in tags
        or tags.get("power") == "substation"
    )


def enclosure_groups(tags):
    groups = []
    if tags.get("amenity") in ENCLOSURE_AMENITIES:
        groups.append(f"amenity={tags['amenity']}")
    if tags.get("office") == "government":
        groups.append("office=government")
    if tags.get("landuse") in ENCLOSURE_LANDUSES:
        groups.append(f"landuse={tags['landuse']}")
    if tags.get("leisure") in ENCLOSURE_LEISURES:
        groups.append(f"leisure={tags['leisure']}")
    if "military" in tags:
        groups.append("military=*")
    if tags.get("power") == "substation":
        groups.append("power=substation")
    return groups

# Snapshot every pre-existing file under osm_extract/out before writing sixth-layer data.
snapshot_rows = []
for path in sorted(p for p in OUT.rglob("*") if p.is_file()):
    if path.name.endswith("_barriers.json") or path.name.endswith("_enclosures.json"):
        continue
    if path.name in {"barriers_enclosures_inventory.json", "barriers_enclosures_meta.json"}:
        continue
    st = path.stat()
    snapshot_rows.append({
        "path": str(path.relative_to(ROOT)).replace("\\", "/"),
        "bytes": st.st_size,
        "sha256": sha256_file(path),
        "last_write_time_asia_taipei": datetime.fromtimestamp(st.st_mtime).astimezone().isoformat(timespec="seconds"),
    })
write_json(AN / "barriers_enclosures_existing_hash_snapshot.json", {
    "scope": "all files under osm_extract/out before sixth-layer extraction",
    "files": len(snapshot_rows),
    "rows": snapshot_rows,
})
print("existing out snapshot", len(snapshot_rows), flush=True)

boundary_doc = json.loads(BOUNDARY_GEOJSON.read_text(encoding="utf-8"))
BOUNDARIES = {}
CITY_NAMES = {}
for feature in boundary_doc["features"]:
    props = feature["properties"]
    BOUNDARIES[props["city_id"]] = shape(feature["geometry"])
    CITY_NAMES[props["city_id"]] = props["name"]
CITY_IDS = tuple(BOUNDARIES)
TREE = STRtree([BOUNDARIES[c] for c in CITY_IDS])
TREE_CITIES = list(CITY_IDS)

barrier_nodes = {}
barrier_ways = {}
enclosure_ways = {}
member_ways = {}
enclosure_relations = {}
relation_member_way_ids = set()

# Relation pass first so multipolygon member ways can be resolved regardless of order.
for rel in (osmium.FileProcessor(str(PBF))
            .with_filter(osmium.filter.EntityFilter(osmium.osm.RELATION))):
    tags = dict(rel.tags)
    if tags.get("type") in {"multipolygon", "boundary"} and matches_enclosure(tags):
        members = [{"type": m.type, "ref": m.ref, "role": m.role} for m in rel.members]
        enclosure_relations[rel.id] = {"id": rel.id, "tags": tags, "members": members}
        for member in members:
            if member["type"] == "w":
                relation_member_way_ids.add(member["ref"])
print("enclosure relations", len(enclosure_relations), "member ways", len(relation_member_way_ids), flush=True)


def way_row(obj):
    ids, coords = [], []
    node_count = 0
    for node_ref in obj.nodes:
        node_count += 1
        loc = node_ref.location
        if loc.valid():
            ids.append(node_ref.ref)
            coords.append((loc.lon, loc.lat))
    if len(coords) != node_count or len(coords) < 2:
        return None
    return {"id": obj.id, "nodes": ids, "coords": coords, "tags": dict(obj.tags)}

# Every barrier node and way.
fp = osmium.FileProcessor(str(PBF))
fp.with_locations()
fp.with_filter(osmium.filter.EntityFilter(osmium.osm.NODE | osmium.osm.WAY))
fp.with_filter(osmium.filter.KeyFilter("barrier"))
for obj in fp:
    tags = dict(obj.tags)
    if isinstance(obj, osmium.osm.Node):
        loc = obj.location
        if loc.valid():
            barrier_nodes[obj.id] = {"id": obj.id, "coord": (loc.lon, loc.lat), "tags": tags}
    else:
        row = way_row(obj)
        if row is not None:
            barrier_ways[obj.id] = row
print("barrier nodes/ways", len(barrier_nodes), len(barrier_ways), flush=True)

# Matching enclosure ways, deduplicated across possible multiple keys.
for key in ENCLOSURE_KEYS:
    fp = osmium.FileProcessor(str(PBF))
    fp.with_locations()
    fp.with_filter(osmium.filter.EntityFilter(osmium.osm.WAY))
    fp.with_filter(osmium.filter.KeyFilter(key))
    for obj in fp:
        if obj.id in enclosure_ways:
            continue
        tags = dict(obj.tags)
        if matches_enclosure(tags):
            row = way_row(obj)
            if row is not None:
                enclosure_ways[obj.id] = row
print("enclosure ways", len(enclosure_ways), flush=True)

# Resolve all member ways needed to assemble multipolygon relation geometry.
if relation_member_way_ids:
    fp = osmium.FileProcessor(str(PBF))
    fp.with_locations()
    fp.with_filter(osmium.filter.EntityFilter(osmium.osm.WAY))
    fp.with_filter(osmium.filter.IdFilter(relation_member_way_ids))
    for obj in fp:
        row = way_row(obj)
        if row is not None:
            member_ways[obj.id] = row
print("multipolygon member ways loaded", len(member_ways), "missing", len(relation_member_way_ids - set(member_ways)), flush=True)

# Assign barrier nodes and complete barrier way geometry.
barrier_node_owners = defaultdict(list)
barrier_node_overlaps = {}
barrier_node_unassigned = []
for node_id, row in barrier_nodes.items():
    point = Point(row["coord"])
    owners = [c for c in TREE_CITIES if BOUNDARIES[c].covers(point)]
    if not owners:
        barrier_node_unassigned.append(node_id)
    if len(owners) > 1:
        barrier_node_overlaps[str(node_id)] = owners
    for city_id in owners:
        barrier_node_owners[city_id].append(node_id)

barrier_way_owners = defaultdict(list)
barrier_way_unassigned = []
for way_id, row in barrier_ways.items():
    line = LineString(row["coords"])
    owners = [c for c in TREE_CITIES if BOUNDARIES[c].intersects(line)]
    if not owners:
        barrier_way_unassigned.append(way_id)
    for city_id in owners:
        barrier_way_owners[city_id].append(way_id)

# Closed enclosure ways become polygons. Ownership uses an interior representative point.
def polygon_from_coords(coords):
    if len(coords) < 4 or coords[0] != coords[-1]:
        return None
    geom = Polygon(coords)
    if not geom.is_valid:
        geom = make_valid(geom)
    polygons = []
    for g in getattr(geom, "geoms", [geom]):
        if g.geom_type == "Polygon" and not g.is_empty:
            polygons.append(g)
    if not polygons:
        return None
    return unary_union(polygons)


def owners_for_polygon(geom):
    if geom is None or geom.is_empty:
        return []
    return [c for c in TREE_CITIES if BOUNDARIES[c].intersects(geom)]

enclosure_way_owners = defaultdict(list)
enclosure_way_geometries = {}
enclosure_way_unassigned = []
enclosure_way_not_closed = []
enclosure_way_invalid = []
for way_id, row in enclosure_ways.items():
    geom = polygon_from_coords(row["coords"])
    if geom is None:
        if len(row["coords"]) < 4 or row["coords"][0] != row["coords"][-1]:
            enclosure_way_not_closed.append(way_id)
        else:
            enclosure_way_invalid.append(way_id)
        continue
    enclosure_way_geometries[way_id] = geom
    owners = owners_for_polygon(geom)
    if not owners:
        enclosure_way_unassigned.append(way_id)
    for owner in owners:
        enclosure_way_owners[owner].append(way_id)

# Assemble multipolygon/boundary enclosure relations.
relation_geometries = {}
relation_owners = defaultdict(list)
relation_unassigned = []
relation_incomplete = []
relation_invalid = []
missing_relation_members = {}
for relation_id, row in enclosure_relations.items():
    outer, inner, missing = [], [], []
    for member in row["members"]:
        if member["type"] != "w":
            continue
        way = member_ways.get(member["ref"])
        if way is None:
            missing.append(member["ref"])
            continue
        line = LineString(way["coords"])
        if member["role"] == "inner":
            inner.append(line)
        elif member["role"] in {"outer", ""}:
            outer.append(line)
    if missing:
        missing_relation_members[str(relation_id)] = missing
    if not outer:
        relation_incomplete.append(relation_id)
        continue
    polygons = list(polygonize(unary_union(outer)))
    if inner:
        inner_polygons = list(polygonize(unary_union(inner)))
        if inner_polygons:
            inner_geom = unary_union(inner_polygons)
            polygons = [p.difference(inner_geom) for p in polygons]
    valid_parts = []
    for polygon in polygons:
        if not polygon.is_valid:
            polygon = make_valid(polygon)
        for g in getattr(polygon, "geoms", [polygon]):
            if g.geom_type == "Polygon" and not g.is_empty:
                valid_parts.append(g)
    if not valid_parts:
        relation_invalid.append(relation_id)
        continue
    geom = unary_union(valid_parts)
    relation_geometries[relation_id] = geom
    owners = owners_for_polygon(geom)
    if not owners:
        relation_unassigned.append(relation_id)
    for owner in owners:
        relation_owners[owner].append(relation_id)

# Serializers preserve all source tags.
def serialize_node(row):
    lon, lat = row["coord"]
    return {"type": "node", "id": row["id"], "lat": lat, "lon": lon, "tags": row["tags"]}


def serialize_way(row):
    return {
        "type": "way", "id": row["id"], "bounds": bounds(row["coords"]),
        "nodes": row["nodes"], "geometry": geom_json(row["coords"]), "tags": row["tags"],
    }


def serialize_member(member):
    type_code = {"n": "node", "w": "way", "r": "relation"}[member["type"]]
    out = {"type": type_code, "ref": member["ref"], "role": member["role"]}
    if member["type"] == "w" and member["ref"] in member_ways:
        out["geometry"] = geom_json(member_ways[member["ref"]]["coords"])
    return out


def serialize_relation(row):
    members = [serialize_member(member) for member in row["members"]]
    coords = [g for member in members for g in member.get("geometry", [])]
    coord_tuples = [(g["lon"], g["lat"]) for g in coords]
    return {
        "type": "relation", "id": row["id"],
        "bounds": bounds(coord_tuples) if coord_tuples else None,
        "members": members, "tags": row["tags"],
    }

barrier_inventory = []
enclosure_inventory = []
city_stats = {}
barrier_value_counts = Counter()
enclosure_group_counts = Counter()
for city_id in CITY_IDS:
    city_dir = OUT / city_id
    city_dir.mkdir(parents=True, exist_ok=True)

    barrier_elements = [serialize_node(barrier_nodes[i]) for i in sorted(barrier_node_owners.get(city_id, []))]
    barrier_elements += [serialize_way(barrier_ways[i]) for i in sorted(barrier_way_owners.get(city_id, []))]
    barrier_elements.sort(key=lambda e: (TYPE_ORDER[e["type"]], e["id"]))
    barrier_path = city_dir / f"{city_id}_barriers.json"
    write_json(barrier_path, {"elements": barrier_elements}, compact=True)

    enclosure_elements = [serialize_way(enclosure_ways[i]) for i in sorted(enclosure_way_owners.get(city_id, []))]
    enclosure_elements += [serialize_relation(enclosure_relations[i]) for i in sorted(relation_owners.get(city_id, []))]
    enclosure_elements.sort(key=lambda e: (TYPE_ORDER[e["type"]], e["id"]))
    enclosure_path = city_dir / f"{city_id}_enclosures.json"
    write_json(enclosure_path, {"elements": enclosure_elements}, compact=True)

    bcounts = Counter(e["type"] for e in barrier_elements)
    ecounts = Counter(e["type"] for e in enclosure_elements)
    for e in barrier_elements:
        barrier_value_counts[str(e["tags"].get("barrier"))] += 1
    for e in enclosure_elements:
        for group in enclosure_groups(e["tags"]):
            enclosure_group_counts[group] += 1

    city_stats[city_id] = {
        "name": CITY_NAMES[city_id],
        "barriers": {
            "nodes": bcounts["node"], "ways": bcounts["way"], "relations": bcounts["relation"],
            "elements": len(barrier_elements), "bytes": barrier_path.stat().st_size,
            "sha256": sha256_file(barrier_path),
        },
        "enclosures": {
            "nodes": ecounts["node"], "ways": ecounts["way"], "relations": ecounts["relation"],
            "elements": len(enclosure_elements), "bytes": enclosure_path.stat().st_size,
            "sha256": sha256_file(enclosure_path),
        },
    }
    barrier_inventory.append({
        "city": city_id, "name": CITY_NAMES[city_id], "kind": "barriers",
        "nodes": bcounts["node"], "ways": bcounts["way"], "relations": bcounts["relation"],
        "elements": len(barrier_elements), "bytes": barrier_path.stat().st_size,
        "path": str(barrier_path.relative_to(ROOT)).replace("\\", "/"),
        "sha256": city_stats[city_id]["barriers"]["sha256"],
    })
    enclosure_inventory.append({
        "city": city_id, "name": CITY_NAMES[city_id], "kind": "enclosures",
        "nodes": ecounts["node"], "ways": ecounts["way"], "relations": ecounts["relation"],
        "elements": len(enclosure_elements), "bytes": enclosure_path.stat().st_size,
        "path": str(enclosure_path.relative_to(ROOT)).replace("\\", "/"),
        "sha256": city_stats[city_id]["enclosures"]["sha256"],
    })
    print("wrote", city_id, "barriers", len(barrier_elements), barrier_path.stat().st_size,
          "enclosures", len(enclosure_elements), enclosure_path.stat().st_size, flush=True)

write_json(OUT / "barriers_enclosures_inventory.json", {
    "barriers": barrier_inventory,
    "enclosures": enclosure_inventory,
})

state = {
    "scope": "round 9 sixth layer: barriers and enclosure polygons",
    "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
    "pbf": str(PBF).replace("\\", "/"),
    "pbf_bytes": PBF.stat().st_size,
    "pbf_sha256": sha256_file(PBF),
    "source": "Geofabrik taiwan-261204.osm.pbf; © OpenStreetMap contributors, ODbL",
    "data_raw_written": False,
    "existing_out_snapshot": "osm_extract/analysis/barriers_enclosures_existing_hash_snapshot.json",
    "selection": {
        "barriers": "every node or way carrying any barrier tag; all values retained",
        "enclosures": {
            "amenity": sorted(ENCLOSURE_AMENITIES),
            "office": ["government"],
            "landuse": sorted(ENCLOSURE_LANDUSES),
            "leisure": sorted(ENCLOSURE_LEISURES),
            "military": "*",
            "power": ["substation"],
            "geometry": "closed ways and type=multipolygon/boundary relations assembled to polygons",
        },
    },
    "assignment": {
        "barrier_nodes": "point covered by county boundary; shared-boundary overlap recorded",
        "barrier_ways": "full geometry retained in every intersected county, not clipped",
        "enclosures": "full polygon retained in every county boundary it intersects, not clipped; no point-based ownership",
    },
    "unique_source": {
        "barrier_nodes": len(barrier_nodes),
        "barrier_ways": len(barrier_ways),
        "enclosure_ways_tagged": len(enclosure_ways),
        "enclosure_ways_polygonized": len(enclosure_way_geometries),
        "enclosure_relations_tagged": len(enclosure_relations),
        "enclosure_relations_polygonized": len(relation_geometries),
    },
    "excluded_or_unassigned": {
        "barrier_nodes": barrier_node_unassigned,
        "barrier_ways": barrier_way_unassigned,
        "enclosure_ways_not_closed": enclosure_way_not_closed,
        "enclosure_ways_invalid": enclosure_way_invalid,
        "enclosure_ways_unassigned": enclosure_way_unassigned,
        "enclosure_relations_incomplete": relation_incomplete,
        "enclosure_relations_invalid": relation_invalid,
        "enclosure_relations_unassigned": relation_unassigned,
        "missing_relation_members": missing_relation_members,
    },
    "barrier_node_boundary_overlaps": barrier_node_overlaps,
    "barrier_value_entry_counts": dict(sorted(barrier_value_counts.items())),
    "enclosure_group_entry_counts": dict(sorted(enclosure_group_counts.items())),
    "cities": city_stats,
    "totals": {
        "cities": len(city_stats),
        "files": 44,
        "barrier_nodes": sum(v["barriers"]["nodes"] for v in city_stats.values()),
        "barrier_ways": sum(v["barriers"]["ways"] for v in city_stats.values()),
        "barrier_elements": sum(v["barriers"]["elements"] for v in city_stats.values()),
        "barrier_bytes": sum(v["barriers"]["bytes"] for v in city_stats.values()),
        "enclosure_ways": sum(v["enclosures"]["ways"] for v in city_stats.values()),
        "enclosure_relations": sum(v["enclosures"]["relations"] for v in city_stats.values()),
        "enclosure_elements": sum(v["enclosures"]["elements"] for v in city_stats.values()),
        "enclosure_bytes": sum(v["enclosures"]["bytes"] for v in city_stats.values()),
    },
    "seconds": round(time.time() - START, 1),
}
write_json(AN / "barriers_enclosures_extraction_state.json", state)
print("DONE", json.dumps(state["totals"], ensure_ascii=False), "seconds", state["seconds"], flush=True)

