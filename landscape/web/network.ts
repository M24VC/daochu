import { arm, type Passage } from './passage'
import { Grid, gap, type Building, type Point } from './collide'
import { hash, unpack } from './world'

type Way = [string, number, number, number, number[], number, number, number, boolean?]
type Tile = {
  i: number
  j: number
  ways: Way[]
  passages?: Passage[]
  oneWay?: Record<number,number>
  roadside?: number[][]
  controls?: number[][]
  halls?: number[][]
  points: [number, number, string][]
  joins: number[][]
  b: Building[]
  decor: number[][]
  approaches?: number[][]
  cover: Uint8Array
}
type Node = Point & { depth?: number; links: Edge[]; light?: Signal }
type Deck = { start: number; sign: number; total: number }
export type Edge = {
  tube?: boolean
  single?: boolean
  trail?: Path
  deck?: Deck
  a: Node
  b: Node
  u: number
  v: number
  length: number
  width: number
  speed: number
}
// actor_7..9 are riders, 10 taxi, 11 light truck, 12 city bus. Half extents in metres.
export const rider=(id:number)=>id>=7&&id<=9
export function size(id:number) {
  if(rider(id))return {half:1,width:.4}
  if(id===12)return {half:5.71,width:1.56}
  return {half:id===10?2.31:id===2?1.86:2.25,width:id===2?.95:1.12}
}
export type Signal = Point & { pole?:Point; angle: number; reach: number; offset: number }
export type Gate = { at: number; node: Point & { light?: Signal }; axis: number; exit: number }
type Position = Point & { lift?: number }
export type Pose = Position & { u: number; v: number; grade?: number }
export const dist = (a: Point, b: Point) => Math.hypot(a.x - b.x, a.y - b.y)
export const shift = (p: Point, u: number, v: number, d: number): Point => ({
  x: p.x + u * d,
  y: p.y + v * d,
})
// Same ramp and cap as the road deck in the tile mesh. Chainage is measured
// on the original way, including when crossing a seam in reverse.
export function along(e: Edge, d: number, side: number) {
  const p = shift(shift(e.a, e.u, e.v, d), e.v, -e.u, side)
  if (e.tube) {
    const t = d/e.length
    return { ...p, lift: -((e.a.depth ?? 0)*(1-t)+(e.b.depth ?? 0)*t) }
  }
  if (!e.deck) return { ...p, lift: 0 }
  const s = e.deck.start + d * e.deck.sign
  return { ...p, lift: 0.14 + Math.min(5, Math.max(0, Math.min(s, e.deck.total - s) * 0.12)) }
}
const speeds: Record<string, number> = {
  motorway: 19,
  trunk: 16,
  primary: 13,
  secondary: 11,
  tertiary: 10,
  residential: 7,
  unclassified: 7,
  living_street: 4,
  service: 4,
}
export const axis = (s: Signal, u: number, v: number) =>
  Math.abs(Math.cos(s.angle) * u + Math.sin(s.angle) * v) < Math.SQRT1_2 ? 1 : 0
// The tiles identify heads, not their timing. Each perpendicular phase gets
// green, amber and an all-red clearance interval, driven by one simulation clock.
export function aspect(s: Signal, dir: number, clock: number) {
  const t = (clock + s.offset + dir * 19) % 38
  return t < 15 ? 2 : t < 18 ? 1 : 0
}

export class Path {
  points: (Position & { s: number })[] = []
  gates: Gate[] = []
  length = 0
  speeds: [number, number][] = []
  speedAt(s: number) {
    for (let i = this.speeds.length - 1; i >= 0; i--) if (this.speeds[i][0] <= s) return this.speeds[i][1]
    return 5
  }
  crossing?: [number, number]
  beacon?: {light:Signal; axis:number}
  span(e: Edge, d: number, side: number) {
    if (e.deck) {
      const start = this.points.at(-1)
      const from = start ? Math.max(0, (start.x - e.a.x) * e.u + (start.y - e.a.y) * e.v) : 0
      for (let k = from + 2; k < d; k += 2) this.add(along(e, k, side))
    }
    this.add(along(e, d, side))
  }
  add(p: Position) {
    const last = this.points.at(-1)
    if (last) {
      const d = dist(last, p)
      if (d < 0.001) return
      this.length += d
    }
    this.points.push({ ...p, s: this.length })
  }
  at(d: number) {
    let lo = 0,
      hi = this.points.length - 1
    while (hi - lo > 1) {
      const mid = (lo + hi) >> 1
      if (this.points[mid].s < d) lo = mid
      else hi = mid
    }
    const a = this.points[lo],
      b = this.points[hi],
      t = Math.max(0, Math.min(1, (d - a.s) / (b.s - a.s)))
    return {
      x: a.x + (b.x - a.x) * t,
      y: a.y + (b.y - a.y) * t,
      lift: (a.lift ?? 0) * (1 - t) + (b.lift ?? 0) * t,
    }
  }
  pose(d: number, look: number): Pose {
    const a = this.at(d - look),
      b = this.at(d + look),
      l = dist(a, b) || 1
    return { ...this.at(d), grade: (b.lift - a.lift) / l, u: (b.x - a.x) / l, v: (b.y - a.y) / l }
  }
}

export async function loadTiles(base: string, keys: string[], fail?: (e: unknown) => void) {
  const tiles = await Promise.all(keys.map(async key => {
    try { return await unpack(base + key + '.bin') as Tile }
    catch (error) { if (!fail) throw error; fail(error) }
  }))
  return tiles.filter((tile): tile is Tile => !!tile)
}

// Keep each original way vertex once. Adjacent tiles have 25 m of overlap;
// discard artificial clip ends and sort the remaining vertices by chainage.
export class Network {
  solids = new Grid()
  lanes = new Grid()
  roads: Edge[] = []
  lights: Signal[] = []
  legacyLights: Signal[] = []
  lamps:Point[]=[]
  stripes: Path[] = []
  entrances: Path[] = []
  private cells = new Map<string, Tile>()
  private nearby: Parameters<Grid['nearby']>[4] = new Set()
  constructor(tiles: Tile[]) {
    const chains = new Map<
      string,
      { deck: number; speed: number; width: number; points: Map<Node, number> }
    >()
    const nodes = new Map<string, Node>()
    const passages = new Map<number, Passage>(), flow = new Map<number,number>()
    for (const tile of tiles) {
      const X = tile.i * 500,
        Y = tile.j * 500
      for (const r of tile.passages ?? []) passages.set(r[0],r)
      for (const [id,dir] of Object.entries(tile.oneWay ?? {})) flow.set(+id,dir)
      this.cells.set(`${tile.i}-${tile.j}`, tile)
      this.solids.buildings(X, Y, tile.b)
      for (const [id, x, y, a] of tile.decor) {
        if(id===0)this.lamps.push({x:X+x+Math.cos(a)*2.22,y:Y+y+Math.sin(a)*2.22})
        if ([2, 3, 4, 5, 11].includes(id)) {
          const small = id === 4 || id === 5
          this.solids.box(
            X + x,
            Y + y,
            small ? 1 : id === 11 ? 1.86 : 2.2,
            small ? 0.37 : 1.09,
            Math.cos(a),
            Math.sin(a),
          )
        } else this.solids.add([[X + x, Y + y]], id < 2 ? 0.22 : 0.24)
      }
      for (const [kind, w, raised, , p, id, start, total, embedded] of tile.ways) {
        if (embedded) continue
        if (['wall', 'guard_rail', 'fence', 'hedge', 'retaining_wall', 'city_wall'].includes(kind)) {
          for (let j = 2; j < p.length; j += 2)
            this.solids.add([[X + p[j - 2] / 100, Y + p[j - 1] / 100, X + p[j] / 100, Y + p[j + 1] / 100]])
        }
        const speed = speeds[kind] ?? 0
        if (!speed && !['footway', 'pedestrian', 'path'].includes(kind)) continue
        const name = `${id}:${total}:${kind}`
        let chain = chains.get(name)
        if (!chain)
          chains.set(name, (chain = { deck: raised ? total : 0, speed, width: w, points: new Map() }))
        let s = start
        for (let k = 0; k < p.length; k += 2) {
          if (k) s += Math.hypot(p[k] - p[k - 2], p[k + 1] - p[k - 1]) / 100
          if (
            (k === 0 || k === p.length - 2) &&
            s > 0.05 &&
            s < total - 0.1 &&
            [p[k], p[k + 1]].some((t) => t === -2500 || t === 52500)
          )
            continue
          const x = X * 100 + p[k],
            y = Y * 100 + p[k + 1],
            key = `${x},${y}`
          let node = nodes.get(key)
          if (!node) nodes.set(key, (node = { x: x / 100, y: y / 100, links: [] }))
          if (!chain.points.has(node)) chain.points.set(node, s)
        }
      }
      this.solids.equipment(X,Y,tile.roadside)
      this.solids.benches(X,Y,tile.halls)
      for (const [x,y,a,,run] of tile.halls??[])
        for (const u of [2,run-2]) this.lamps.push({x:X+x+Math.cos(a)*u,y:Y+y+Math.sin(a)*u})
      for (const [x,y,angle,offset] of tile.controls??[])
        this.lights.push({x:X+x,y:Y+y,angle,offset,reach:0})
      for (const [x, y, kind] of tile.controls ? [] : tile.points) {
        if (kind !== 'traffic_signals') continue
        // Match the offset and orientation of the existing signal housing.
        let best = Infinity,
          angle = 0,
          reach = 0
        for (const [ty, width, , , p] of tile.ways) {
          if (width < 3 || ty === 'rail') continue
          for (let i = 2; i < p.length; i += 2) {
            const a = x - p[i - 2] / 100,
              b = y - p[i - 1] / 100,
              u = (p[i] - p[i - 2]) / 100,
              v = (p[i + 1] - p[i - 1]) / 100
            const t = Math.min(1, Math.max(0, (a * u + b * v) / (u * u + v * v)))
            const d = Math.hypot(a - u * t, b - v * t) - Math.min(width, 14) * 0.03
            if (d < best) {
              best = d
              angle = Math.atan2(v, u)
              reach = width / 2 + 0.56
            }
          }
        }
        const [sx,sy] = arm(tile.passages,X+x,Y+y,Math.cos(angle),Math.sin(angle),reach)
        this.lights.push({
          x: X + x,
          y: Y + y,
          angle,
          pole: {x:X+x+sx,y:Y+y+sy},
          reach,
          offset: hash(Math.round(X + x), Math.round(Y + y)) * 38,
        })
        this.legacyLights.push(this.lights.at(-1)!)
        this.solids.add([[X+x+sx,Y+y+sy]], 0.13)
      }
      for (const [x,y,angle,,, ,length] of tile.approaches??[]) {
        const route=new Path(),p={x:X+x,y:Y+y},u=Math.cos(angle),v=Math.sin(angle)
        route.add(shift(p,u,v,.6));route.add(shift(p,u,v,length))
        this.entrances.push(route)
      }
      for (const [x, y, a, w] of tile.joins) {
        const route = new Path(),
          u = Math.cos(a),
          v = Math.sin(a),
          mid = { x: X + x, y: Y + y }
        const near = shift(mid, v, -u, w / 2 + 0.65),
          far = shift(mid, -v, u, w / 2 + 0.65)
        route.add(shift(near, u, v, 6))
        route.add(near)
        route.add(far)
        route.add(shift(far, u, v, -6))
        route.crossing = [6, route.length - 6]
        this.stripes.push(route)
      }
    }
    for (const [key,{ points, speed, width, deck }] of chains) {
      const direction = flow.get(parseInt(key))
      const line = [...points].sort((a, b) => a[1] - b[1])
      for (let i = 1; i < line.length; i++) {
        const [a, s] = line[i - 1],
          [b, t] = line[i],
          length = dist(a, b)
        if (length < 0.025 || Math.abs(t - s - length) > 0.6) continue
        if (speed && !deck) this.lanes.add([[a.x, a.y, b.x, b.y]], width / 2)
        for (const [from, to] of [
          [a, b],
          [b, a],
        ]) {
          if (direction && speed && (from === a) !== (direction > 0)) continue
          const e = {
            single: !!direction,
            deck: deck ? { start: from === a ? s : t, sign: from === a ? 1 : -1, total: deck } : undefined,
            a: from,
            b: to,
            length,
            width,
            speed,
            u: (to.x - from.x) / length,
            v: (to.y - from.y) / length,
          }
          if (speed && width >= 2.6) from.links.push(e)
          this.roads.push(e)
        }
      }
    }
    // Reuse surface nodes only at open ends. An XY crossing at depth must
    // neither introduce a turn nor inherit a traffic light from above.
    const paths: Node[][] = []
    for (const [,kind,width,dir,,curve] of passages.values()) {
      const speed = speeds[kind] ?? (kind === 'track' ? 3 : 0)
      const line = curve.map(([x,y,depth]) => {
        const key = `${Math.round(x*100)},${Math.round(y*100)}` + (depth ? `:${depth}` : '')
        let n = nodes.get(key)
        if (!n) nodes.set(key,n={x,y,depth,links:[]})
        return n
      })
      if (!speed) {
        paths.push(line)
        continue
      }
      for (let j=1; j<line.length; j++) for (const sign of dir ? [dir] : [1,-1]) {
        const a = line[sign>0 ? j-1 : j], b = line[sign>0 ? j : j-1], length = dist(a,b)
        if (length < .005) continue
        const e = {a,b,width,speed,length,tube:true,single:!!dir,u:(b.x-a.x)/length,v:(b.y-a.y)/length}
        a.links.push(e)
        this.roads.push(e)
      }
    }
    // Connect mapped stair flights and their underground corridor before
    // selecting a pedestrian route. Never join to an overlying sidewalk.
    while (paths.length) {
      const line = paths.pop()!
      for (let end=0; end<2; end++) {
        line.reverse()
        while (line.at(-1)!.depth) {
          const n = line.at(-1), k = paths.findIndex(p => p[0]===n || p.at(-1)===n)
          if (k<0) break
          const p = paths.splice(k,1)[0]
          if (p[0]!==n) p.reverse()
          line.push(...p.slice(1))
        }
      }
      const trail = new Path(), a = line[0], b = line.at(-1)!, length = dist(a,b) || 1
      for (const p of line) trail.add({x:p.x,y:p.y,lift:-(p.depth??0)})
      this.roads.push({a,b,length:trail.length,u:(b.x-a.x)/length,v:(b.y-a.y)/length,width:2,speed:0,trail})
    }
    // Multiple heads on a divided junction must use the same reference clock.
    // A head aligned with the cross street sees the opposite phase.
    const centres: Signal[]=[]
    for (const s of this.lights.sort((a,b)=>a.x-b.x||a.y-b.y)) {
      const ref=centres.find(c=>dist(c,s)<18)
      if(ref && s.reach)s.offset=(ref.offset+19*axis(ref,Math.cos(s.angle),Math.sin(s.angle)))%38
      else centres.push(s)
      let best = 8,
        match: Node | undefined
      for (const n of nodes.values())
        if (!n.depth && n.links.length && dist(s, n) < best) {
          best = dist(s, n)
          match = n
        }
      if (match) match.light = s
    }
    for (const path of this.stripes) {
      const p=path.at(path.length/2), [a,b]=path.points.slice(1,3)
      let best=11
      for (const light of this.lights) if (dist(light,p)<best) {
        best=dist(light,p)
        path.beacon={light,axis:axis(light,(b.x-a.x)/dist(a,b),(b.y-a.y)/dist(a,b))}
      }
    }
  }
  density({ x, y }: Point) {
    const t = this.cells.get(`${Math.floor(x / 500)}-${Math.floor(y / 500)}`)
    if (!t) return 0
    const k = Math.round((x % 500) / 5) + 101 * Math.round((y % 500) / 5)
    if (t.cover[k] === 10 && t.b.length < 40) return 0.025
    return Math.min(1, 0.06 + t.b.length / 205 + (t.cover[k] === 50 ? 0.28 : 0))
  }
  // A swept line of overlapping discs covers the complete oriented car box.
  clear(p: Pose, car: boolean, marked = false, model=0) {
    const { x, y, u, v } = p
    if (!this.cells.has(`${Math.floor(x / 500)}-${Math.floor(y / 500)}`)) return false
    if ((p.lift ?? 0) < -1.6) return true
    const set = this.nearby
    set.clear()
    // Negative lift identifies an explicit underground footway, including
    // the first stair. The surface lane mask has no vertical information.
    if (!car && !marked && (p.lift ?? 0) >= 0) {
      this.lanes.nearby(x, y, x, y, set)
      for (const shape of set) if (gap(shape, x, y) < -0.36) return false
      set.clear()
    }
    const r = !car ? 1 : model===12? 7.5 : 3.6
    this.solids.nearby(x - r, y - r, x + r, y + r, set)
    for (const shape of set) {
      if (!car) {
        if (gap(shape, x, y) < 0.055) return false
        continue
      }
      // Keep the existing minimum traffic reservation even for small vehicles.
      const n=model===12?8:3, reach=model===12?5.71:model===10?2.31:2.22
      for (let k = -n; k <= n; k++) {
        const t=k*reach/n
        if(gap(shape,x+t*u,y+t*v)<(model===12?1.34:.9))return false
      }
    }
    return true
  }
}

export function drive(first: Edge, random: () => number, model=0) {
  const route = new Path()
  const bus=model===12, bike=rider(model)
  const lane = (e: Edge) => e.single && e.width<5 ? 0 : bike ? Math.max(.28,e.width/2-.72) : Math.max(.05,Math.min(e.width*(bus?.25:.22),e.width/2-1.18))
  let edge = first
  route.add(along(first, 0, lane(first)))
  for (let i = 0; i < 350 && route.length < 700; i++) {
    route.speeds.push([route.length, edge.speed])
    const e = edge,
      n = e.b,
      options = n.links.filter((o) => o.b !== e.a && (bus
        ? o.width>=7.2 && o.speed>=10 && o.u*e.u+o.v*e.v>.84
        : o.u*e.u+o.v*e.v>-.68))
    if (!options.length) {
      route.span(e, e.length, lane(e))
      break
    }
    let next = options[Math.floor(random() * options.length)]
    if (random() < 0.72)
      for (const o of options) {
        if (o.u * e.u + o.v * e.v + o.speed * 0.03 > next.u * e.u + next.v * e.v + next.speed * 0.03)
          next = o
      }
    const inset = Math.min(bus?12:6, e.length * 0.42, next.length * 0.42)
    const a = along(e, e.length - inset, lane(e)),
      b = along(next, inset, lane(next))
    route.span(e, e.length - inset, lane(e))
    const control = !!n.light || n.links.length > 2
    // Reserve a scooter waiting pocket ahead of the car stop on main approaches.
    const queue=bus?4:bike?-1.15:n.light&&e.width>=6?3.6:0
    const at = route.length + inset - (control ? Math.max(7.4, ...n.links.map((l) => l.width / 2 + 4))+queue : 0)
    for (let k = 1; k <= 8; k++) {
      const t = k / 8,
        f = 1 - t,
        h = inset * 0.62 * 3 * t * f
      route.add({
        lift: a.lift * f + b.lift * t,
        x: a.x * f * f * (1 + 2 * t) + b.x * t * t * (1 + 2 * f) + h * (f * e.u - t * next.u),
        y: a.y * f * f * (1 + 2 * t) + b.y * t * t * (1 + 2 * f) + h * (f * e.v - t * next.v),
      })
    }
    if (control)
      route.gates.push({
        node: { x: n.x, y: n.y, light: n.light },
        at,
        axis: n.light ? axis(n.light, e.u, e.v) : 0,
        exit: route.length + 2,
      })
    edge = next
  }
  route.gates.sort((a, b) => a.at - b.at)
  return route
}
