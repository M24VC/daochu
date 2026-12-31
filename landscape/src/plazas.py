"""Vector paving and traffic islands. All insets and planting are estimates."""
import math
import numpy as np
import shapely as sh
from common import REG
from inventory import osm


def plazas(lines, land, buildings, zone):
    parking = [p for kind,p in land if kind=='parking' and p.area>0]
    paved = sh.union_all(parking).intersection(REG).difference(zone)
    # Keep the entire terminal verge continuous up to adjacent streets.
    for _,t,g in osm('buildings'):
        if (t.get('amenity')=='bus_station' or t.get('building')=='train_station') and not zone.intersects(g):
            # Keep a straight-edged forecourt even if only a terminal outline is mapped.
            paved = paved.union(g.buffer(9,join_style='mitre').intersection(REG))
    # Extend large lots to the edge of their apron without rolling the
    # rasterised yard classification back over the surveyed boundary.
    apron = [p.buffer(2.6,join_style='mitre') for p in sh.get_parts(paved) if p.area>120]
    paved = sh.union_all([paved,*apron]).intersection(REG)
    paved = paved.difference(sh.union_all([zone]+[p for k,p in land if k in ('water','park','pitch')]))
    tagged = {k for k,t,_ in osm('roads') if t.get('junction') in ('roundabout','circular')}
    segments=[];widths=[];islands=[]
    for l,k,width,raised,_,key in lines:
        if raised or l.is_empty or width<2.5: continue
        if key not in tagged:
            if k in ('rail','track','pedestrian') or not l.is_ring: continue
            if 4*math.pi*sh.Polygon(l).area/l.length**2 < .88: continue
        segments.append(l);widths.append(width)
    for loop in sh.get_parts(sh.polygonize(segments)):
        # Follow the inner lane edge through tagged split ways as well as closed rings.
        cuts = [l.buffer(w/2) for l,w in zip(segments,widths) if loop.boundary.intersection(l).length]
        for p in sh.get_parts(loop.difference(sh.union_all(cuts))):
            if p.area < 8 or not REG.covers(p) or zone.intersects(p): continue
            if any(p.intersects(b[0]) for b in buildings) or p.intersects(paved): continue
            xy = sh.get_coordinates(p.exterior)[:-1]
            for _ in range(3):
                nxt = np.roll(xy,-1,axis=0)
                xy = np.stack([.75*xy+.25*nxt,.25*xy+.75*nxt],axis=1).reshape(-1,2)
            ring = sh.Polygon(xy)
            if ring.is_valid: islands.append(sh.orient_polygons(ring))
    return list(sh.get_parts(paved)), islands
