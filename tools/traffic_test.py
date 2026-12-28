"""Run against the local Vite server on port 8872. Check 10 minutes at 20 Hz."""
import gzip
import json
import math
from pathlib import Path

import msgpack
import numpy as np
import shapely as sh
from playwright.sync_api import sync_playwright

LAND = Path(__file__).resolve().parents[1] / 'landscape'
DATA = next(p / 'region' for p in [LAND / 'out', LAND / 'sample'] if (p / 'region/index.json').exists())


def reference(keys):
    buildings, walls, asphalt, paint = [], [], [], []
    for key in keys:
        tile = msgpack.unpackb(gzip.decompress((DATA / (key + '.bin')).read_bytes()))
        x, y = tile['i']*500, tile['j']*500

        def points(flat):
            return np.asarray(flat).reshape((-1, 2)) / 100 + [x, y]

        for row in tile['b']:
            opts = row[9] if len(row) > 9 else {}
            rings = list(map(points, opts.get('ground', [] if opts.get('clear') else row[7])))
            for count in opts.get('islands', [len(rings)] if rings else []):
                buildings.append(sh.make_valid(sh.Polygon(rings[0], rings[1:count])))
                rings = rings[count:]
            for u, v in opts.get('piers', []):
                buildings.append(sh.box(x+u-.38, y+v-.38, x+u+.38, y+v+.38))
        for ty, width, raised, _, line, *_ in tile['ways']:
            if raised:
                continue
            geometry = sh.LineString(points(line))
            if ty in ('wall', 'guard_rail', 'fence', 'retaining_wall', 'city_wall'):
                walls.append(geometry)
            if ty in ('motorway','trunk','primary','secondary','tertiary','residential','service','unclassified','living_street'):
                asphalt.append(geometry.buffer(width*.35))  # central 70% of the carriageway
        for u, v, angle, w in tile['joins']:
            across = np.array([-math.sin(angle), math.cos(angle)]) * (w/2 + .7)
            p = np.array([x+u, y+v])
            paint.append(sh.LineString([p-across, p+across]).buffer(1.26, cap_style='flat'))
    return [sh.STRtree(group) for group in (buildings, buildings+walls, asphalt, paint)]


BOOT = '''async ({keys,x,y}) => {
 const {Network,loadTiles,drive,Path,aspect}=await import('/network.ts'),{Simulation}=await import('/simulation.ts')
 // A bridge represented twice with different clipped ends. Test both directions.
 const bridge=new Network([0,1].map(i=>({i,j:0,decor:[],b:[],points:[],joins:[],cover:[],
   ways:[['primary',7,1,2,i?[ -2500,5000,6000,5000 ]:[44000,5000,52500,5000],1,i?35:0,120]]})))
 if(bridge.roads.length!==2)throw Error('seam topology')
 for(const edge of bridge.roads){
   const path=drive(edge,()=>0)
   if(Math.abs(path.at(60).lift-5.14)>.001 || Math.abs(path.at(10).lift-1.34)>.001 ||
      Math.abs(path.at(110).lift-1.34)>.001 || Math.abs(path.length-120)>.01)throw Error('bridge')
   if((path.at(60).y-50)*edge.u>=0)throw Error('wrong side')
 }
 const test=new Simulation(bridge,()=>.5),route=new Path()
 route.add({x:10,y:10});route.add({x:100,y:10});route.speeds.push([0,9])
 const lamp={x:60,y:10,angle:0,offset:0}
 const target={x:30,y:10,u:1,v:0}
 const driver={...route.pose(0,1),id:1,car:true,s:0,gate:0,route,pace:1,speed:0,distance:0,delay:0}
 const wait=player=>{for(let i=0;i<140;i++)test.step(.05,target,2,()=>true,player)}
 test.actors=[driver];wait(target)
 if(driver.speed!==0||driver.x>27||driver.x<24)throw Error('player stop')
 const walker={...target,x:40,id:2,car:false,wait:60,route,s:30,dir:1,pace:1,speed:0,blend:0}
 test.actors.push(walker);wait()
 if(driver.speed!==0||driver.x>37||driver.x<34)throw Error('pedestrian stop')
 test.actors.pop();test.clock=19;route.gates.push({node:{light:lamp,...lamp},axis:0,at:42,exit:56});wait()
 if(aspect(lamp,0,test.clock)!==0||Math.abs(driver.s-42)>.01)throw Error('red stop')
 test.clock=38;wait()
 if(aspect(lamp,0,test.clock)!==2||driver.gate!==1||driver.s<50)throw Error('green restart')
 const net=new Network(await loadTiles('/region/',keys))
 let seed=40203
 const sim=new Simulation(net,()=>((seed=(Math.imul(seed,1664525)+1013904223)>>>0)/4294967296))
 const eye={x,y,u:0,v:1}, totals={overlap:0,red:0,green:0,wait:0,seams:0,carMetres:0,footMetres:0,crossings:0}
 function overlaps(a,b){
   if(Math.hypot(a.x-b.x,a.y-b.y)>5)return false
   const c=Math.abs(a.u*b.u+a.v*b.v),s=Math.abs(a.u*b.v-a.v*b.u)
   return [a,b].every(p=>Math.abs((a.x-b.x)*p.u+(a.y-b.y)*p.v)<2.2*(1+c)+1.085*s &&
     Math.abs((a.x-b.x)*p.v-(a.y-b.y)*p.u)<1.085*(1+c)+2.2*s)
 }
 window.runTrial=()=>{
   const cars=[],people=[]
   for(let k=0;k<600;k++){
     const before=new Map(sim.actors.map(a=>[a.id,{x:a.x,y:a.y,s:a.s,g:a.gate}]))
     const heading=sim.clock*.22
     sim.step(.05,eye,2,p=>(p.x-x)*Math.sin(heading)+(p.y-y)*Math.cos(heading)>Math.hypot(p.x-x,p.y-y)*.65,eye)
     for(const a of sim.actors){
       const prev=before.get(a.id)
       if(a.car)cars.push(a.x,a.y,a.u,a.v);else people.push(a.x,a.y)
       if(!prev)continue
       const d=Math.hypot(prev.x-a.x,prev.y-a.y)
       if(!a.car){
         totals.footMetres+=d
         const z=a.route.crossing
         if(z&&((a.s>=z[1]&&prev.s<z[1])||(a.s<=z[0]&&prev.s>z[0])))totals.crossings++
         continue
       }
       totals.carMetres+=d
       if(Math.floor(a.x/500)!==Math.floor(prev.x/500)||Math.floor(a.y/500)!==Math.floor(prev.y/500))totals.seams++
       for(const b of sim.actors)if(b.car&&a.id>b.id&&overlaps(a,b))totals.overlap++
       const gate=a.route.gates[prev.g],lamp=gate?.node.light
       if(!lamp)continue
       const red=(sim.clock+lamp.offset+19*gate.axis)%38>=18
       if(a.s>gate.at && prev.s<=gate.at)red?totals.red++:totals.green++
       if(red&&a.speed===0&&Math.abs(a.s-gate.at)<.3)totals.wait++
     }
   }
   return {cars,people,totals}
 }
}'''


def main():
    config = json.loads((DATA/'index.json').read_text(encoding='utf8'))
    x, y = config['views'][0][:2]
    keys = [f'{i}-{j}' for i, j in config['tiles'] if abs(i-x//500)<=1 and abs(j-y//500)<=1]
    buildings, walls, lanes, stripes = reference(keys)
    intrusion = middle = through = 0
    with sync_playwright() as pw:
        browser = pw.chromium.launch(channel='chrome')
        page = browser.new_page()
        page.goto('http://127.0.0.1:8872/region/index.json', timeout=10000)
        page.evaluate(BOOT, dict(keys=keys, x=x, y=y))
        for _ in range(20):
            batch = page.evaluate('runTrial()')
            car = np.array(batch['cars']).reshape((-1, 4))
            f = car[:, 2:]*2.2
            r = car[:, [3,2]]*[1.085,-1.085]
            shapes = sh.polygons(car[:, None, :2]+np.stack((f+r, f-r, -f-r, -f+r), axis=1))
            intrusion += buildings.query(shapes, 'intersects').shape[1]
            points = sh.points(np.array(batch['people']).reshape((-1,2)))
            through += walls.query(points, 'dwithin', distance=.29).shape[1]
            middle += len(set(lanes.query(points,'intersects')[0])-set(stripes.query(points,'intersects')[0]))
        browser.close()
    counts = batch['totals']
    print(json.dumps(dict(counts, carInside=intrusion, pedWall=through, pedRoad=middle)))
    assert counts['green'] and counts['wait'] and counts['seams'] and counts['crossings']
    assert not (counts['overlap'] or counts['red'] or intrusion or through or middle)


if __name__ == '__main__':
    main()
