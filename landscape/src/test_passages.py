"""Exercise the exported underpass profiles in the local Vite app (DAOCHU_PORT)."""
from photos import browser, load

TRIAL = """async () => {
  const {Network,drive,loadTiles} = await import('/network.ts')
  const {Walking} = await import('/walking.ts')
  const {Simulation,conflicts} = await import('/simulation.ts')
  const {height} = await import('/world.ts')
  const {covered,floorAt} = await import('/passage.ts')
  const [west,south,east,north] = tw.config.bounds
  const walk = new Walking(east-west,north-south)
  const keys = tw.config.tiles.map(([i,j])=>`${i}-${j}`)
  const tiles = await loadTiles('/region/',keys), net = new Network(tiles)
  const terrain = new Map(), profiles = new Map()
  walk.prepare(new Map(keys.map(k=>[k,{d:0,url:`/region/${k}.bin`}])))
  while (walk.waiting) await new Promise(done=>setTimeout(done,20))
  for (const t of tiles) {
    const k = `${t.i}-${t.j}`
    // Isolate the profile and building collisions from transient vehicles.
    walk.street(k,500*t.i,500*t.j,new Float32Array())
    let value = 0
    terrain.set(k,Float32Array.from(new Int16Array(t.z.slice().buffer),
      (v,i)=>(value=(i%101?value:0)+v)/20))
    for (const r of t.passages ?? []) profiles.set(r[0],r)
  }
  const floor = (x,y)=>height(terrain.get(`${Math.floor(x/500)}-${Math.floor(y/500)}`),x%500,y%500)
  const counts = {sections:0,steps:0,car:0,person:0,roof:0}
  for (const row of profiles.values()) {
    const [id,,,,,c] = row
    // A section can start at an underground joint. Start on its actual layer.
    walk.land()
    walk.depth = c[0][2]
    walk.eye = c[0][3]
    let old = {x:c[0][0],y:c[0][1]}
    for (let i=1; i<c.length; i++) {
      const a = c[i-1], b = c[i], n = Math.ceil(Math.hypot(a[0]-b[0],a[1]-b[1])/.065)
      if (covered(row,a,b)) {
        const x = (a[0]+b[0])/2, y = (a[1]+b[1])/2
        const upper = {x,y,u:1,v:0}, lower = {...upper,lift:-a[2]}
        if (conflicts(upper,true,lower,true)) throw Error('layer collision '+id)
        if (floorAt([row],x,y,0,0)?.depth && i>2 && i<c.length-2 &&
            covered(row,c[i-2],a) && covered(row,b,c[i+1])) throw Error('roof '+id)
        counts.roof++
      }
      for (let k=1; k<=n; k++) {
        const x=a[0]+(b[0]-a[0])*k/n, y=a[1]+(b[1]-a[1])*k/n
        const z=walk.step(old.x,old.y,x-old.x,y-old.y,floor)
        const level=a[3]+(b[3]-a[3])*k/n
        if (!z || Math.hypot(z.x-x,z.y-y)>.035 || Math.abs(walk.surface(x,y,floor)-level)>.15)
          throw Error('walk '+id+' at '+i)
        old=z
        counts.steps++
      }
    }
    counts.sections++
  }
  for (const edge of net.roads.filter(e=>e.trail || (e.tube && !e.a.depth))) {
    const car=!!edge.tube, route=car ? drive(edge,()=>.1) : edge.trail
    const sim=new Simulation(net,()=>.8)
    const end=car ? route.points.find(q=>q.s>5 && q.lift===0)?.s ?? route.length : route.length
    const actor={...route.pose(0,.1),car,route,model:car?0:3,s:0,gate:0,pace:car?1:1.5,
                 dir:1,wait:0,speed:0,distance:0,delay:0,blend:0}
    sim.actors=[actor]
    let low=0
    for (let k=0; k<5000 && actor.s<end-.22; k++) {
      sim.step(.05,actor,2,()=>true)
      low=Math.min(low,actor.lift)
    }
    if (actor.s<end-.22 || low> -2 || Math.abs(actor.lift)>.4) throw Error('route '+edge.a.x)
    counts[car?'car':'person']++
  }
  return counts
}"""


if __name__ == '__main__':
    with browser(1000, 650) as (_, page):
        load(page, '?view=0&clean')
        result = page.evaluate(TRIAL)
        print(result)
        assert all(result.values())
