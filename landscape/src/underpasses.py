"""Build profiles before clipping to tiles. Distances and depths are metres."""
from collections import defaultdict
import math, zlib
from shapely.ops import substring
import shapely as sh
from common import E, N, REG, C
from grade import terrain
from inventory import osm, num
from extras import excluded


def direction(tags):
    value = tags.get('oneway', 'yes' if tags.get('junction') == 'roundabout' or tags.get('highway')=='motorway' else 'no')
    return -1 if value == '-1' else int(value in ('yes','true','1'))


def alignment(line, end):
    x,y = line.coords[end]
    a,b = line.interpolate(min(line.length,5)*(1 if end==0 else -1)).coords[0]
    length = math.hypot(a-x,b-y) or 1
    return (a-x)/length,(b-y)/length


def profiles(zone, z, surface=None):
    links=defaultdict(list);ways={};below=set();oneway={}
    for key,t,line in osm('roads'):
        if excluded(t) or line.geom_type!='LineString' or line.length<.1: continue
        k=t['highway'].removesuffix('_link');flow=direction(t);layer=int(float(t.get('layer') or 0))
        code=zlib.crc32(key.encode());oneway[code]=flow
        if t.get('bridge','no')!='no' or not REG.covers(line) or zone.intersects(line): continue
        foot=k in ('steps','path','footway','cycleway','pedestrian')
        width=num(t.get('width')) or num(t.get('lanes'))*3.1 or (2 if foot else 3.5 if flow else C['widths'].get(k,4))
        ways[key]=(line,k,width,flow,foot,layer,code)
        if t.get('tunnel','no')!='no' or layer<0: below.add(key)
        for end in (0,-1):links[line.coords[end]].append((key,end))
    # Follow the most collinear continuation at short portals. A two-ended
    # connector between covered sections stays down throughout.
    ramps=defaultdict(set);joints=set()
    for key in sorted(below):
        line,k,w,flow,foot,layer,code=ways[key]
        for end in (0,-1):
            pt=line.coords[end];dx,dy=alignment(line,end);candidates=[]
            for other,at in links[pt]:
                if other==key or ways[other][4]!=foot:continue
                if other in below:joints.add(pt);break
                u,v=alignment(ways[other][0],at)
                if dx*u+dy*v<-.75:candidates.append((dx*u+dy*v,other,at))
            else:
                if line.length<(32 if foot else 100) and candidates and k!='steps':
                    _,other,at=min(candidates);ramps[other].add(at);joints.add(pt)
    # Keep mapped rail crossings on the lid, including very short service subways.
    rails=sh.STRtree([g for g,k,*_ in surface or [] if k=='rail'])
    result=[];corridors=[];rest={}
    for key in sorted(below|set(ramps)):
        line,k,width,flow,foot,layer,code=ways[key];L=line.length
        if key in ramps and len(ramps[key])==1:
            start=0 in ramps[key];run=min(L,18 if foot else 42 if k=='service' else 55)
            if L>run+.05:
                rest[key]=substring(line,run,L) if start else substring(line,0,L-run)
                line=substring(line,0,run) if start else substring(line,L-run,L)
                L=line.length
        if k=='tertiary' and not flow:width=min(width,5.8)
        if k=='residential' and flow:width=min(width,2.7)
        depth=3.2 if foot else 5.5
        connected=[line.coords[i] in joints for i in (0,-1)]
        reach=min(18 if foot else 50,L*(.34 if not any(connected) else .84))
        limits=[reach,reach]
        for j in rails.query(line,predicate='crosses'):
            s=line.project(line.intersection(rails.geometries[j]).centroid)
            limits=[min(limit,max(.1,d-4)) for limit,d in zip(limits,[s,L-s])]
        curve=[]
        for x,y in sh.segmentize(line,3).coords:
            s=line.project(sh.Point(x,y));a,b=s,L-s
            if key in below:
                scale=min(1,1 if connected[0] else a/limits[0],1 if connected[1] else b/limits[1])
            elif len(ramps[key])==2:scale=1
            else:scale=max(0,1-(a if 0 in ramps[key] else b)/L)
            d=round(depth*scale,3)
            curve.append([round(x-E,2),round(y-N,2),d,round(terrain(z,x-E,y-N)/20-d,3)])
        corridor=line.buffer(width/2+.72)
        result.append((corridor,[code,k,width,flow,layer,curve,key in below]))
        corridors.append(corridor)
    # A short approach pinched between a rail crossing and an intersection
    # cannot safely absorb a full descent. Close the complete connected link,
    # including its ramps, instead of sending traffic down a near-vertical cut.
    closed=set()
    def joints_of(row):return {tuple(p[:2]) for p in (row[5][0],row[5][-1]) if p[2]}
    # Limit the estimated grade in both directions. Keep surface endpoints
    # fixed and leave at least 4.8 m below a covered vehicle crossing.
    for _,r in result:
        if r[1] in ('footway','path','pedestrian','steps','cycleway'):continue
        curve=r[5]
        for order in [1,-1]:
            seq=curve[::order]
            for a,b in zip(seq,seq[1:-1]):
                delta=.175*math.dist(a[:2],b[:2])
                ground=b[3]+b[2]
                required=4.8 if r[6] and b[2]>=4.8 else .04
                b[3]=round(min(ground-required,a[3]+delta,max(a[3]-delta,b[3])),3)
                b[2]=round(ground-b[3],3)
    for _,r in result:
        if r[1] not in ('footway','path','pedestrian','steps','cycleway') and any(
                abs(a[3]-b[3])>.22*math.dist(a[:2],b[:2]) for a,b in zip(r[5],r[5][1:])):
            closed.add(r[0])
    while closed:
        ends=set().union(*(joints_of(r) for _,r in result if r[0] in closed))
        more={r[0] for _,r in result if ends & joints_of(r)}-closed
        if not more:break
        closed.update(more)
    if surface is not None:
        for j,(line,k,w,b,n,key) in enumerate(surface):
            if key in below or key in ramps:
                surface[j]=(rest.get(key,sh.LineString()),k,w,b,n,key)
    from common import WORK,save
    save(WORK/'closed-passages.json',[r for _,r in result if r[0] in closed])
    return [(g,r) for g,r in result if r[0] not in closed],corridors,oneway


def facilities():
    for source in ('enclosures','buildings'):
        for _,t,p in osm(source):
            if t.get('office')=='government' or t.get('amenity') in ('bus_station','townhall','school','hospital','university','college','police','fire_station'):
                yield p
