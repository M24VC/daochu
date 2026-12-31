import { floorAt, type Passage } from './passage'
import { flight, offset } from './steps'
import type { Furniture } from './props'
import { Collision, Grid, type Building } from './collide'
import { lowland } from './materials'
import { partial } from './progress'
import { unpack } from './world'

declare const __STREET_SOLIDS__: (number[][] | null)[]
type Floor = (x: number, y: number) => number
type Approach = { x: number; y: number; u: number; v: number; level: number; run: number; rise: number }
type Target = { d: number; url: string }
type Footprint = { a: number; b: number; c: number; d: number }

// The render worker only returns the triangulated facades. Read the small
// compressed records for the neighbourhood, independently of visual LOD.
// An outline can straddle the edge of its owning 500 m tile.
export class Walking extends Collision {
  readonly missing = new Set<string>()
  private tiles = new Map<string, { ready: boolean; required: boolean }>()
  private sizes = new Map<number, Footprint>()
  private dirty = true
  private expected = new Set<string>()
  private approaches = new Map<string, Approach[]>()
  private tunnels = new Map<string, Passage[]>()
  get lift() { return -this.depth }
  private tunnel(x:number, y:number, radius=0) {
    const rows = this.tunnels.get(`${Math.floor(x/500)}-${Math.floor(y/500)}`)
    return rows && floorAt(rows, x, y, this.depth, radius)
  }
  private eye = NaN
  waiting = 0

  prepare(targets: Map<string, Target>) {
    for (const key of this.tiles.keys()) {
      if ((targets.get(key)?.d ?? Infinity) <= 600) continue
      this.tiles.delete(key)
      this.tunnels.delete(key)
      this.approaches.delete(key)
      this.layers.delete(key)
    }
    this.expected.clear()
    this.waiting = 0
    for (const [key, { d, url }] of targets) {
      if (d < 100) this.expected.add(key)
      if (this.missing.has(key) || (d > 300 && !this.tiles.has(key))) continue
      let state = this.tiles.get(key)
      if (!state) {
        const entry = { ready: false, required: false }
        this.tiles.set(key, (state = entry))
        unpack(url)
          .then(
            ({
              i,
              j,
              b,
              roadside = [],
              halls = [],
              passages = [],
              approaches = [],
            }: {
              i: number
              j: number
              b: Building[]
              roadside?: number[][]
              halls?: number[][]
              passages?: Passage[]
              approaches?: number[][]
            }) => {
              if (this.tiles.get(key) !== entry) return
              const grid = new Grid()
              grid.buildings(i * 500, j * 500, b)
              grid.equipment(i*500,j*500,roadside)
              grid.benches(i*500,j*500,halls)
              for (const [x,y,a,level,run,rise] of halls) approaches.push([x,y,a,level,run,rise,run])
              if (passages.length) this.tunnels.set(key,passages)
              this.approaches.set(
                key,
                approaches.map(([x, y, a, level, run, rise]) => ({
                  x: x + i * 500,
                  y: y + j * 500,
                  u: Math.cos(a),
                  v: Math.sin(a),
                  level,
                  run,
                  rise,
                })),
              )
              this.layers.set(key, grid)
              entry.ready = true
              if (entry.required) this.waiting--
              this.dirty = true
            },
          )
          .catch((e) => {
            if (this.tiles.get(key) !== entry) return
            this.tiles.delete(key)
            if (entry.required) this.waiting--
            this.missing.add(key)
            partial(e)
          })
      }
      state.required = d <= 250
      if (state.required && !state.ready) this.waiting++
    }
  }

  // Reserve physical space from tile placements before the optional GLBs arrive.
  // Detailed geometry takes over from these conservative bounds as it loads.
  reserve(
    key: string,
    X: number,
    Y: number,
    trees: Float32Array,
    decor: number[][],
    streetKit: number[][],
  ) {
    const grid = new Grid(),
      kit = new Grid()
    for (const [id, x, y, a] of decor) {
      if (id < 2) grid.add([[X + x, Y + y]], id ? 0.2 : 0.24)
      else if (id === 6 || id === 7) grid.add([[X + x, Y + y]], 0.43)
      else if ([2, 3, 4, 5, 11].includes(id)) {
        const bike = id === 4 || id === 5
        grid.box(
          X + x,
          Y + y,
          bike ? 1 : id === 11 ? 1.87 : 2.21,
          bike ? 0.37 : 1.09,
          Math.cos(a),
          Math.sin(a),
        )
      }
    }
    for (let k = 0; k < trees.length; k += 5) {
      const id = lowland.models[trees[k + 3]]?.id ?? ''
      if (!/_(shrub|silvergrass)_/.test(id))
        grid.add([[X + trees[k], Y - trees[k + 2]]], id.includes('_bamboo_') ? 1.64 : 0.49)
    }
    for (const [id, x, y, , angle, scale] of streetKit) {
      const bounds = __STREET_SOLIDS__[id]
      if (!bounds) continue
      const [[l, , b], [r, , t]] = bounds,
        c = Math.cos(angle),
        s = Math.sin(angle)
      const u = ((l + r) * scale) / 2,
        v = ((b + t) * scale) / 2
      kit.box(
        X + x + c * u + s * v,
        Y + y + s * u - c * v,
        ((r - l) * scale) / 2,
        ((t - b) * scale) / 2,
        c,
        s,
      )
    }
    this.layers.set('pending:' + key, grid)
    this.streetKit(key, kit)
  }
  releaseReservations() {
    for (const key of this.layers.keys()) if (key.startsWith('pending:')) this.layers.delete(key)
    this.dirty = true
  }

  // Fixed street meshes are quads. Use their actual upright sides, including
  // the offset posts at road junctions. Ignore kerbs, wires and paint.
  street(key: string, x: number, y: number, p?: Float32Array) {
    if (!p) return this.removeStreet(key)
    const grid = new Grid()
    for (let i = 0; i < p.length; i += 12) {
      if (p[i + 10] - p[i + 1] < 1.1 || p[i + 7] - p[i + 4] < 1.1) continue
      if (p[i] !== p[i + 9] || p[i + 2] !== p[i + 11]) continue
      grid.add([[x + p[i], y - p[i + 2], x + p[i + 3], y - p[i + 5]]])
    }
    this.layers.set('street:' + key, grid)
    this.dirty = true
  }

  removeStreet(key: string) {
    this.layers.delete('street:' + key)
    this.layers.delete('kit:' + key)
    this.layers.delete('pending:' + key)
  }

  // At a tile seam the closest lamp or tree can belong to either tile.
  unsafe(x: number, y: number) {
    // Don't enter a missing tile, or the band in which its buildings may extend.
    for (const key of this.missing) {
      const [i, j] = key.split('-').map(Number)
      if (Math.abs(x - i * 500 - 250) < 340 && Math.abs(y - j * 500 - 250) < 340) return true
    }
    return false
  }
  ready(x: number, y: number) {
    if (this.waiting) return false
    for (const a of [x - 8, x + 8])
      for (const b of [y - 8, y + 8]) {
        const key = Math.floor(a / 500) + '-' + Math.floor(b / 500)
        if (this.expected.has(key) && !this.layers.has('street:' + key)) return false
      }
    return this.layers.has('street:' + Math.floor(x / 500) + '-' + Math.floor(y / 500))
  }

  // Read the placed near instances only when Furniture refreshes. This tracks
  // actual visibility, LOD limits, orientation and tree scale without recreating
  // the placement algorithm. Measure the base once per model, below the canopy.
  props(furniture: Furniture) {
    const grid = new Grid()
    for (const [key, { parts, n, stem }] of furniture.sets) {
      if (!n || key % 3) continue // Only the near instance is relevant to a walker.
      if (stem !== undefined) {
        // Contact comes from the stem mesh, never the alpha-masked foliage.
        if (!stem) continue
        const m = parts[0].instanceMatrix.array
        for (let i = 0; i < n * 16; i += 16)
          grid.add([[m[i + 12], -m[i + 14]]], stem * Math.hypot(m[i], m[i + 2]))
        continue
      }
      const id = key / 3
      let size = this.sizes.get(id)
      if (!size) {
        let a = Infinity,
          b = Infinity,
          c = -Infinity,
          d = -Infinity
        for (const part of parts) {
          const p = part.geometry.attributes.position
          for (let i = 0; i < p.count; i++) {
            if (p.getY(i) > 1.5) continue
            a = Math.min(a, p.getX(i))
            c = Math.max(c, p.getX(i))
            b = Math.min(b, p.getZ(i))
            d = Math.max(d, p.getZ(i))
          }
        }
        if (!Number.isFinite(a)) continue
        this.sizes.set(id, (size = { a, b, c, d }))
      }
      const { a, b, c, d } = size,
        m = parts[0].instanceMatrix.array
      for (let i = 0; i < n * 16; i += 16) {
        const x = m[i + 12],
          y = -m[i + 14],
          u = m[i],
          v = -m[i + 2]
        if (id < 2) {
          grid.add([[x, y]], Math.max(-a, -b, c, d) * Math.hypot(u, v))
        } else {
          // Matrix column 2 points south in map space. Keep asymmetric bumpers.
          grid.box(
            x + ((a + c) * u + (b + d) * v) / 2,
            y + ((a + c) * v - (b + d) * u) / 2,
            (c - a) / 2,
            (d - b) / 2,
            u,
            v,
          )
        }
      }
    }
    this.layers.set('props', grid)
    this.dirty = true
  }

  // The approach starts at the door and points downhill. Match the rendered
  // landing, individual tread tops and ramp lip, including across tile seams.
  surface(x: number, y: number, ground: Floor, smooth = false, sole = false) {
    const floor = this.tunnel(x,y)
    if (floor?.depth) return floor.level
    let z = ground(x, y)
    // Ownership follows the building, which can extend well beyond its tile.
    // Search all prepared neighbours, including flights across a tile boundary.
    for (const entries of this.approaches.values()) {
      for (const a of entries) {
        const dx = x - a.x,
          dy = y - a.y
        if (Math.abs(dx) > a.run + 1 || Math.abs(dy) > a.run + 1) continue
        const d = dx * a.u + dy * a.v,
          side = Math.abs(dx * a.v - dy * a.u)
        if (d < -1e-7 || d > a.run || side > 0.765) continue
        if (side > 0.7 && d > flight(a.run, a.rise).landing) continue
        z = Math.max(z, a.level - offset(a.run, a.rise, d, smooth && !sole))
      }
    }
    return z
  }

  streetKit(key: string, grid: Grid) {
    this.layers.set('kit:' + key, grid)
    this.dirty = true
  }

  camera(x: number, y: number, ground: Floor, dt: number) {
    const target = this.surface(x, y, ground, true)
    if (!Number.isFinite(this.eye)) this.eye = target
    const delta = (target - this.eye) * (1 - Math.exp(-24 * dt))
    this.eye += Math.max(-0.2, Math.min(0.2, delta))
    return this.eye
  }

  land() {
    this.depth = 0
    this.eye = NaN
    this.dirty = true
  }

  step(x: number, y: number, dx: number, dy: number, ground?: Floor) {
    if (Number.isNaN(this.eye)) this.depth = this.tunnel(x,y)?.depth ?? 0
    const start = this.dirty ? this.stand(x, y) : { x, y }
    if (!start || this.unsafe(start.x, start.y)) return
    if (!this.ready(start.x, start.y)) return null
    this.dirty = false
    let end = start
    // Substep sprinting and prevent entering the solid side of a high landing.
    // One tread per frame bounds the vertical movement even on a slow frame.
    if (dx || dy) {
      const steps = Math.ceil(Math.hypot(dx, dy) / 0.1)
      const base = ground ? this.surface(start.x, start.y, ground) : 0
      for (let i = 0; i < steps; i++) {
        const next = this.move(end.x, end.y, dx / steps, dy / steps)
        if (this.unsafe(next.x, next.y) || !this.ready(next.x, next.y)) break
        if (ground && Math.abs(this.surface(next.x, next.y, ground) - base) > 0.24) break
        const passage = this.tunnel(next.x,next.y,.29)
        if (passage?.wall || Math.abs((passage?.depth ?? 0)-this.depth)>.24) break
        this.depth = passage?.depth ?? 0
        end = next
      }
    }
    return { ...end, dx: end.x - start.x, dy: end.y - start.y }
  }
}
