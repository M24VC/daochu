"""Run on the Vite server indicated by DAOCHU_PORT. No site-specific coordinates."""
from photos import browser, load

CHECK = """async () => {
  const {Network,loadTiles,aspect}=await import('/network.ts')
  const {Simulation}=await import('/simulation.ts')
  const {Streetside}=await import('/streetside.ts')
  const {Walking}=await import('/walking.ts')
  const {Grid,Collision}=await import('/collide.ts')
  const {height}=await import('/world.ts')
  const [e,n,E,N]=tw.config.bounds
  const walk=new Walking(E-e,N-n), kit=new Streetside(walk), body=new Collision(E-e,N-n)
  const keys=tw.config.tiles.map(([i,j])=>`${i}-${j}`)
  const tiles=await loadTiles('/region/',keys), net=new Network(tiles), grid=new Grid()
  const counts={signals:net.lights.length,contacts:0,stops:0,stairs:0,wires:0}
  body.layers.set('equipment',grid)
  walk.prepare(new Map(keys.map(k=>[k,{d:0,url:`/region/${k}.bin`}])))
  const until=performance.now()+60000
  while (walk.waiting || !kit.road.ready) {
    if (performance.now()>until) throw Error('assets or collision data not ready')
    await new Promise(resolve=>setTimeout(resolve,50))
  }
  const bindings=new Set(net.roads.filter(r=>r.b.light).map(r=>r.b.light))
  if (bindings.size!==net.lights.length) throw Error('signal without traffic node')
  const worker=new Worker('/worker.ts',{type:'module'}), terrain=new Map(), stairs=[]
  for (const tile of tiles) {
    const {i,j}=tile, k=`${i}-${j}`, X=i*500, Y=j*500
    const t=await new Promise((ok,fail)=>{
      worker.onmessage=e=>e.data.error?fail(e.data.error):ok(e.data)
      worker.onerror=fail
      worker.postMessage({url:`/region/${k}.bin`,lod:0,q:tw.config.levels[2],forest:1})
    })
    terrain.set(k,t.z)
    walk.street(k,X,Y,t.street.p)
    grid.equipment(X,Y,t.roadside)
    for (const [id,x,y] of t.roadside) {
      if (!kit.road.models.get(id)?.every(l=>l.length)) throw Error('missing LOD '+id)
      if (!kit.road.library.models[id].blocksWalking) continue
      if (body.clearance(X+x,Y+y)>=0) throw Error('missing obstacle '+id)
      counts.contacts++
    }
    for (const [x,y,...rest] of tile.halls) stairs.push([X+x,Y+y,...rest])
    counts.wires+=tile.cables.length
  }
  worker.terminate()
  for (const path of net.stripes) {
    if (!path.beacon) continue
    const {light,axis}=path.beacon, start=path.crossing[0]-.01
    const sim=new Simulation(net,()=>.8)
    const actor={...path.pose(start,.1),car:false,model:3,s:start,route:path,dir:1,
                 pace:1.3,blend:0,distance:0,speed:0,delay:0,wait:0}
    sim.actors=[actor]
    sim.clock=60-light.offset-19*axis
    if (aspect(light,axis,sim.clock)!==0) throw Error('test clock')
    sim.step(.05,actor,2,()=>true)
    if (actor.s>start) throw Error('entered on red')
    counts.stops++
  }
  const floor=(x,y)=>height(terrain.get(`${Math.floor(x/500)}-${Math.floor(y/500)}`),x%500,y%500)
  for (const [x,y,a,level,run] of stairs) {
    const dx=Math.cos(a), dy=Math.sin(a)
    let p={x:x+dx*(run+.4),y:y+dy*(run+.4)}
    walk.land()
    for (let j=0;j<Math.ceil((run+.4)/.05);j++) {
      const next=walk.step(p.x,p.y,-dx*.05,-dy*.05,floor)
      if (!next) throw Error('station gate')
      p=next
    }
    if (Math.abs(walk.surface(p.x,p.y,floor)-level)>.04) throw Error('landing')
    counts.stairs++
  }
  return counts
}"""

if __name__ == '__main__':
    with browser(1200, 720) as (_, page):
        load(page, '?view=0&clean')
        print(page.evaluate(CHECK))
