import json
from pathlib import Path
from shapely.geometry import LineString, Polygon, mapping
from shapely.ops import polygonize, unary_union
from shapely.validation import make_valid
from pyproj import Geod

AN = Path("osm_extract/analysis")
S = json.loads((AN / "boundary_subset.json").read_text(encoding="utf-8"))
N = {int(k): tuple(map(float, v)) for k, v in S["nodes"].items()}
W = {int(k): v for k, v in S["ways"].items()}
R = {int(k): v for k, v in S["relations"].items()}
CITY_MAP = {
    "基隆市": "keelung", "臺北市": "taipei", "新北市": "newtaipei", "桃園市": "taoyuan",
    "新竹市": "hsinchu_city", "新竹縣": "hsinchu_county", "苗栗縣": "miaoli", "臺中市": "taichung",
    "彰化縣": "changhua", "南投縣": "nantou", "雲林縣": "yunlin", "嘉義市": "chiayi_city",
    "嘉義縣": "chiayi_county", "臺南市": "tainan", "高雄市": "kaohsiung", "屏東縣": "pingtung",
    "宜蘭縣": "yilan", "花蓮縣": "hualien", "臺東縣": "taitung", "澎湖縣": "penghu",
    "金門縣": "kinmen", "連江縣": "lienchiang",
}
GEOD = Geod(ellps="WGS84")

def ring_area(a):
    xs, ys = a.exterior.coords.xy
    area, _ = GEOD.polygon_area_perimeter(xs, ys)
    return abs(area)

def valid_polys(g):
    if g.is_empty:
        return []
    if g.geom_type == "Polygon":
        return [g] if g.is_valid else [p for p in getattr(make_valid(g), "geoms", [make_valid(g)]) if p.geom_type == "Polygon"]
    if g.geom_type in ("MultiPolygon", "GeometryCollection"):
        out = []
        for p in g.geoms:
            out.extend(valid_polys(p))
        return out
    return []

features = []
summary = []
manifest = {}
for name, cid in CITY_MAP.items():
    rel = next((r for r in R.values() if r["tags"].get("name") == name), None)
    if rel is None:
        raise RuntimeError(f"relation not found: {name}")
    outer, inner, missing = [], [], []
    for m in rel["members"]:
        if m["type"] != "w" or m["role"] not in ("outer", "inner"):
            continue
        w = W.get(m["ref"])
        if not w:
            missing.append(m["ref"])
            continue
        coords = [N[n] for n in w["nodes"] if n in N]
        if len(coords) < 2:
            missing.append(m["ref"])
            continue
        line = LineString(coords)
        (inner if m["role"] == "inner" else outer).append(line)
    op = valid_polys(unary_union(list(polygonize(unary_union(outer)))) if outer else Polygon())
    geom = unary_union(op) if op else Polygon()
    if inner:
        ip = valid_polys(unary_union(list(polygonize(unary_union(inner)))))
        if ip:
            geom = geom.difference(unary_union(ip))
    parts = valid_polys(geom)
    total, holes = 0.0, 0
    for p in parts:
        a = ring_area(p)
        for h in p.interiors:
            a -= ring_area(Polygon(h))
            holes += 1
        total += max(a, 0.0)
    bbox = geom.bounds if parts else (None, None, None, None)
    props = {
        "relation_id": rel["id"], "name": name, "city_id": cid,
        "raw_parts": len(parts), "holes": holes, "area_km2": round(total / 1e6, 3),
        "bounds": [round(v, 7) for v in bbox] if parts else None,
        "outer_ways": sum(1 for m in rel["members"] if m["type"] == "w" and m["role"] == "outer"),
        "inner_ways": sum(1 for m in rel["members"] if m["type"] == "w" and m["role"] == "inner"),
        "missing_boundary_ways": missing, "complete": not missing,
    }
    if parts:
        features.append({"type": "Feature", "properties": props, "geometry": mapping(geom)})
    summary.append(props)
    manifest[cid] = {"relation_id": rel["id"], "name": name, "missing_ways": missing}

(AN / "county_boundaries.geojson").write_text(json.dumps({"type": "FeatureCollection", "features": features}, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
(AN / "boundary_summary_v2.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
(AN / "boundary_manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
print("features", len(features), "complete", sum(1 for r in summary if r["complete"]))
for r in summary:
    print(r["city_id"], r["relation_id"], r["raw_parts"], r["holes"], r["area_km2"], "missing", r["missing_boundary_ways"])