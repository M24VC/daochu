"""Scan project PBF for tagged land use, sensitive boundaries and point infrastructure."""

from common import *
import osmium as osm
import re

pat = re.compile(
    "軍事|營區|軍營|陸軍|海軍|空軍|國防部|後備指揮部|憲兵|military|barracks|army base", re.I
)


def excluded(t):
    return t.get("landuse") == "military" or "military" in t or bool(pat.search(t.get("name", "")))


def extra():
    p = PRIVATE / "extra-land-v2.json"
    if p.exists():
        return read(p)
    x0, y0, x1, y1 = BBOX
    rows = []
    proc = (
        osm.FileProcessor(os.path.relpath(ROOT.parent / "data/osm_taiwan" / C["osm"]))
        .with_locations("flex_mem")
        .with_filter(
            osm.filter.KeyFilter("military", "landuse", "natural", "name", "highway", "power", "amenity", "leisure", "parking")
        )
    )
    for f in proc:
        t = f.tags
        special = t.get("amenity") in ("parking", "school", "kindergarten", "university", "college") or t.get("leisure") in ("park", "playground", "pitch", "stadium", "sports_centre", "garden") or t.get("parking")
        if f.is_node():
            if not (x0 <= f.lon <= x1 and y0 <= f.lat <= y1):
                continue
            if (
                t.get("highway") not in ("street_lamp", "traffic_signals")
                and t.get("power") != "pole"
                and not excluded(t) and not special
            ):
                continue
            xy = [(f.lon, f.lat)]
        elif f.is_way() and (t.get("landuse") or t.get("natural") or special or excluded(t)):
            if not len(f.nodes) or not f.nodes[0].location.valid():
                continue
            p0 = f.nodes[0]
            if not (x0 - 0.12 <= p0.lon <= x1 + 0.12 and y0 - 0.12 <= p0.lat <= y1 + 0.12):
                continue
            xy = [(n.lon, n.lat) for n in f.nodes if n.location.valid()]
            if len(xy) < 2 or not sh.box(*BBOX).intersects(sh.LineString(xy)):
                continue
        else:
            continue
        rows.append([f.id, dict(t), xy])
    save(p, rows)
    return rows


if __name__ == "__main__":
    print("OSM extras", len(extra()))
