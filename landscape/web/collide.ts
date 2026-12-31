import roadsideBounds from 'virtual:roadside-bounds'

// Horizontal coordinates are metres east/north, not Three's x/z.
export type Point = { x: number; y: number }
type Outline = { rings: number[][]; radius: number }
type BuildingOptions = { clear?: number; ground?: number[][]; piers?: number[][] }
export type Building = [
  string,
  string,
  number,
  number,
  number,
  string,
  number[],
  number[][],
  number,
  BuildingOptions?,
]
export const radius = 0.29
const cell = 10,
  skin = 0.0001
const clamp = (n: number, lo: number, hi: number) => Math.min(hi, Math.max(lo, n))

// A one-point ring is a post, two points a fence, closed rings use even-odd fill
// (including holes and disjoint parts of a recessed ground floor).
export function gap(s: Outline, x: number, y: number) {
  let inside = false,
    min = Infinity
  for (const p of s.rings) {
    for (let i = 0, j = p.length - 2; i < p.length; j = i, i += 2) {
      const ax = p[j],
        ay = p[j + 1],
        u = p[i] - ax,
        v = p[i + 1] - ay
      const dx = x - ax,
        dy = y - ay
      if (ay > y !== p[i + 1] > y && dx < (u * dy) / v) inside = !inside
      const t = clamp((dx * u + dy * v) / (u * u + v * v || 1), 0, 1)
      min = Math.min(min, (dx - u * t) ** 2 + (dy - v * t) ** 2)
    }
  }
  return (inside ? -1 : 1) * Math.sqrt(min) - s.radius - radius
}

export class Grid {
  benches(X:number,Y:number,rows:number[][]=[]) {
    for (const [x,y,a,,run] of rows) for (const side of [-1,1]) {
      const c=Math.cos(a),s=Math.sin(a),d=run-2.9
      this.box(X+x+c*d-side*s*1.35,Y+y+s*d+side*c*1.35,1.32,.24,c,s)
    }
  }
  equipment(X:number,Y:number,rows:number[][]=[]) {
    for (const [id,u,v,,a] of rows) {
      const [kind,[[l,,b],[r,,t]],solid]=roadsideBounds[id]
      if (!solid) continue
      const x=X+u,y=Y+v,c=Math.cos(a),s=Math.sin(a)
      if (kind==='signal'||kind==='pole') this.add([[x,y]],kind==='signal'?.24:.2)
      else this.box(x+(c*(l+r)+s*(b+t))/2,y+(s*(l+r)-c*(b+t))/2,(r-l)/2,(t-b)/2,c,s)
    }
  }
  private cells = new Map<string, Outline[]>()

  add(rings: number[][], padding = 0) {
    const shape = { rings, radius: padding }
    let a = Infinity,
      b = Infinity,
      c = -Infinity,
      d = -Infinity
    for (const ring of rings)
      for (let k = 0; k < ring.length; k += 2) {
        a = Math.min(a, ring[k])
        c = Math.max(c, ring[k])
        b = Math.min(b, ring[k + 1])
        d = Math.max(d, ring[k + 1])
      }
    const r = padding + radius + skin
    for (let i = Math.floor((a - r) / cell); i <= (c + r) / cell; i++)
      for (let j = Math.floor((b - r) / cell); j <= (d + r) / cell; j++) {
        const key = i + ':' + j
        let bucket = this.cells.get(key)
        if (!bucket) this.cells.set(key, (bucket = []))
        bucket.push(shape)
      }
  }

  buildings(x: number, y: number, rows: Building[]) {
    for (const [, , , , , , , upper, , opts] of rows) {
      const ground = opts?.ground ?? (opts?.clear ? [] : upper)
      if (ground.length) this.add(ground.map((p) => p.map((v, i) => v / 100 + (i % 2 ? y : x))))
      // Unlike the centimetre rings, pier coordinates are already metres.
      for (const [a, b] of opts?.piers ?? []) this.box(x + a, y + b, 0.38, 0.38)
    }
  }

  box(x: number, y: number, halfX: number, halfY: number, cos = 1, sin = 0) {
    const a = halfX * cos,
      b = halfX * sin,
      c = -halfY * sin,
      d = halfY * cos
    this.add([
      [x - a - c, y - b - d, x + a - c, y + b - d, x + a + c, y + b + d, x - a + c, y - b + d],
    ])
  }

  nearby(x: number, y: number, u: number, v: number, out: Set<Outline>) {
    for (let i = Math.floor(Math.min(x, u) / cell); i <= Math.max(x, u) / cell; i++)
      for (let j = Math.floor(Math.min(y, v) / cell); j <= Math.max(y, v) / cell; j++) {
        const bucket = this.cells.get(i + ':' + j)
        if (bucket) for (const item of bucket) out.add(item)
      }
  }
}

export class Collision {
  readonly layers = new Map<string, Grid>()
  private local = new Set<Outline>()
  private width: number
  private height: number
  constructor(width: number, height: number) {
    this.width = width
    this.height = height
    const edges = new Grid()
    // Keep the camera inside the region even after sliding along an oblique wall.
    for (const x of [0, width]) edges.add([[x, 0, x, height]])
    for (const y of [0, height]) edges.add([[0, y, width, y]])
    this.layers.set('bounds', edges)
  }

  protected depth = 0
  private query(x: number, y: number, u = x, v = y) {
    this.local.clear()
    if (this.depth > 1.6) this.layers.get('traffic')?.nearby(x,y,u,v,this.local)
    else for (const grid of this.layers.values()) grid.nearby(x, y, u, v, this.local)
    return this.local
  }

  private clearance(x: number, y: number) {
    let free = Math.min(x, y, this.width - x, this.height - y) - radius
    for (const shape of this.query(x, y)) free = Math.min(free, gap(shape, x, y))
    return free
  }

  // Only run on landing or when nearby geometry changes. Subdivide nearest
  // squares first. A penetration deeper than the half-diagonal rules out the
  // entire square, including when several adjacent buildings overlap.
  stand(x: number, y: number): Point | undefined {
    if (this.clearance(x, y) >= 0) return { x, y }
    let best = Infinity,
      found: Point | undefined
    const search = (a: number, b: number, h: number) => {
      const d = Math.hypot(a - x, b - y),
        diagonal = h * Math.SQRT2
      if (d - diagonal >= best - 0.005) return
      const room = this.clearance(a, b)
      if (room >= skin && d < best) {
        found = { x: a, y: b }
        best = d
      }
      if (room + diagonal < skin || h < 0.004) return
      const s = h / 2,
        u = a < x ? s : -s,
        v = b < y ? s : -s
      search(a + u, b + v, s)
      search(a - u, b + v, s)
      search(a + u, b - v, s)
      search(a - u, b - v, s)
    }
    for (let h = 1; h <= Math.max(this.width, this.height) * 2; h *= 2) {
      search(x, y, h)
      if (best <= h) break
    }
    return found
  }

  // Sweep the whole disc against segment interiors and round end caps. Each
  // contact removes only inward motion; a second normal can stop a corner.
  move(x: number, y: number, dx: number, dy: number): Point {
    for (let pass = 0; pass < 5; pass++) {
      const speed2 = dx * dx + dy * dy
      if (speed2 < 1e-14) break
      let time = 1,
        nx = 0,
        ny = 0
      for (const s of this.query(x, y, x + dx, y + dy)) {
        const r = radius + s.radius
        for (const p of s.rings) {
          for (let i = 0, j = p.length - 2; i < p.length; j = i, i += 2) {
            const a = x - p[j],
              b = y - p[j + 1],
              u = p[i] - p[j],
              v = p[i + 1] - p[j + 1]
            const toward = -(a * dx + b * dy)
            if (toward > 0) {
              const disc = toward * toward - speed2 * (a * a + b * b - r * r)
              if (disc > 0) {
                const t = (toward - Math.sqrt(disc)) / speed2
                if (t >= -1e-8 && t < time) {
                  time = Math.max(0, t)
                  nx = (a + t * dx) / r
                  ny = (b + t * dy) / r
                }
              }
            }
            const cross = u * b - v * a,
              rate = v * dx - u * dy
            if (cross * rate <= 0) continue
            const len = Math.sqrt(u * u + v * v),
              side = Math.sign(cross)
            const t = (cross - side * r * len) / rate
            if (t < -1e-8 || t >= time) continue
            const at = (a + t * dx) * u + (b + t * dy) * v
            if (at < 0 || at > len * len) continue
            time = Math.max(0, t)
            nx = (-side * v) / len
            ny = (side * u) / len
          }
        }
      }
      const step = time === 1 ? 1 : Math.max(0, time - skin / Math.sqrt(speed2))
      x += dx * step
      y += dy * step
      if (time === 1) break
      const inward = dx * nx + dy * ny
      dx = (dx - inward * nx) * (1 - step)
      dy = (dy - inward * ny) * (1 - step)
    }
    return { x, y }
  }
}
