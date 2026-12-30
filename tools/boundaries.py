"""Generate the web overview from OSM county extracts. Run with the extract directory as argument."""
import json
import sys
from pathlib import Path

import shapely as sh
from pyproj import Transformer
from shapely.ops import polygonize
from shapely.affinity import affine_transform

PROJECT = Transformer.from_crs(4326, 3826, always_xy=True).transform
OUTPUT = Path(__file__).resolve().parents[1] / 'landscape/web/counties.json'
INSETS = {'lienchiang', 'kinmen', 'penghu'}


def area(relation, role):
    lines = [sh.LineString([PROJECT(n['lon'], n['lat']) for n in w['geometry']])
             for w in relation['members'] if w['type'] == 'way' and w['role'] == role]
    return sh.union_all(list(polygonize(lines)))


def path(geo):
    # Snap with topology repair before SVG serialization. Rounding the coordinates
    # independently can fold narrow inlets back across their own coastline.
    projected = affine_transform(geo, [1/57, 0, 0, -1/57, 3250-250000/57, 390+2800000/57])
    snapped = sh.set_precision(projected, 1)
    if not snapped.is_valid:
        raise ValueError('Invalid outline after quantization')
    parts = []
    for p in sh.get_parts(snapped):
        if not isinstance(p, sh.Polygon) or p.area < 5:
            continue
        for ring in (p.exterior, *p.interiors):
            points = [(int(x), int(y)) for x,y in ring.coords[:-1]]
            if len(set(points)) >= 3:
                parts.append('M'+' '.join(f'{x},{y}' for x,y in points)+'Z')
    return ''.join(parts)


def build(folder):
    counties, coast = {}, []
    for file in sorted(folder.glob('*/*_boundary.json')):
        key = file.parent.name
        relation = json.loads(file.read_bytes())['elements'][0]
        region = area(relation, 'outer').difference(area(relation, 'inner')).buffer(0)
        if key not in INSETS:
            # Main viewport covers Taiwan and the adjacent small islands.
            region = region.intersection(sh.box(140000, 2410000, 360000, 2802000))
            coast.append(region)
        counties[key] = region
    # Simplify the complete coverage to preserve common edges and enclaves.
    simplified = sh.coverage_simplify(list(counties.values()), 190)
    for key,region in zip(counties, simplified):
        outline = path(region)
        if not outline or not region.is_valid:
            raise ValueError(key)
        counties[key] = outline

    if len(counties) != 22:
        raise ValueError('Expected 22 counties and cities')
    island = max(sh.get_parts(sh.union_all(coast)), key=lambda p:p.area)
    contours = [path(island.buffer(d).simplify(1200)) for d in (3200,7000,12000,19000,29000)]
    data = json.dumps(dict(counties=counties, contours=contours), separators=(',', ':')).encode()
    if len(data) > 500000:
        raise ValueError('Overview exceeds 500 kB')
    OUTPUT.write_bytes(data)
    print(len(data), 'bytes')


if __name__ == '__main__':
    build(Path(sys.argv[1]))
