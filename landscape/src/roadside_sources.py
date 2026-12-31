"""Only import geometric hints. No business names, text or contact information."""

import os
import osmium as osm
import shapely as sh
from common import BBOX, C, ROOT, FWD, PRIVATE, REG, read, save
from extras import excluded


def sources(zone):
    cache = PRIVATE / 'roadside-v1.json'
    if not cache.exists():
        features = []
        west, south, east, north = BBOX
        proc = osm.FileProcessor(os.path.relpath(ROOT.parent / 'data/osm_taiwan' / C['osm']))
        keys = (
            'power',
            'highway',
            'amenity',
            'barrier',
            'advertising',
            'public_transport',
            'man_made',
            'street_cabinet',
            'traffic_signals:direction',
            'crossing',
            'shop',
            'parking',
        )
        for obj in proc.with_locations('flex_mem').with_filter(osm.filter.KeyFilter(*keys)):
            if obj.is_node():
                if not west <= obj.lon <= east or not south <= obj.lat <= north:
                    continue
                g = sh.Point(FWD.transform(obj.lon, obj.lat))
            elif obj.is_way() and len(obj.nodes) > 2 and obj.nodes[0].location.valid():
                if (
                    obj.tags.get('amenity') not in ('parking', 'parking_space', 'motorcycle_parking', 'bus_station')
                    and 'shop' not in obj.tags
                ):
                    continue
                node = obj.nodes[0]
                if not west - 0.02 < node.lon < east + 0.02 or not south - 0.02 < node.lat < north + 0.02:
                    continue
                coords = [FWD.transform(n.lon, n.lat) for n in obj.nodes if n.location.valid()]
                if coords[0] != coords[-1]:
                    continue
                g = sh.Polygon(coords).buffer(0)
            else:
                continue
            if not REG.intersects(g) or excluded(obj.tags):
                continue
            tags = {k: obj.tags[k] for k in keys if k in obj.tags}
            if 'shop' in tags:
                tags['shop'] = True
            features.append([tags, sh.to_geojson(g)])
        save(cache, features)
    for tags, geom in read(cache):
        p = sh.from_geojson(geom)
        if not p.intersects(zone):
            yield tags, p
