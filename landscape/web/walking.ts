import type { Furniture } from './props'
import { Collision, Grid, type Building } from './collide'
import { unpack } from './world'

type Target = { d: number; url: string }
type Footprint = { a: number; b: number; c: number; d: number }

// The render worker only returns the triangulated facades. Read the small
// compressed records for the neighbourhood, independently of visual LOD.
// An outline can straddle the edge of its owning 500 m tile.
export class Walking extends Collision {
  private tiles = new Map<string, { ready: boolean; required: boolean }>()
  private sizes = new Map<number, Footprint>()
  private dirty = true
  private expected = new Set<string>()
  waiting = 0

  prepare(targets: Map<string, Target>, errors: string[]) {
    for (const key of this.tiles.keys()) {
      if ((targets.get(key)?.d ?? Infinity) <= 600) continue
      this.tiles.delete(key)
      this.layers.delete(key)
    }
    this.expected.clear()
    this.waiting = 0
    for (const [key, { d, url }] of targets) {
      if (d < 100) this.expected.add(key)
      if (d > 500 && !this.tiles.has(key)) continue
      let state = this.tiles.get(key)
      if (!state) {
        const entry = { ready: false, required: false }
        this.tiles.set(key, (state = entry))
        unpack(url)
          .then(({ i, j, b }: { i: number; j: number; b: Building[] }) => {
            if (this.tiles.get(key) !== entry) return
            const grid = new Grid()
            grid.buildings(i * 500, j * 500, b)
            this.layers.set(key, grid)
            entry.ready = true
            if (entry.required) this.waiting--
            this.dirty = true
          })
          .catch((e) => {
            if (this.tiles.get(key) !== entry) return
            this.tiles.delete(key)
            errors.push(String(e))
            console.error(e)
          })
      }
      state.required = d <= 250
      if (state.required && !state.ready) this.waiting++
    }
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
  }

  // At a tile seam the closest lamp or tree can belong to either tile.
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

  land() {
    this.dirty = true
  }

  step(x: number, y: number, dx: number, dy: number) {
    const start = this.dirty ? this.stand(x, y) : { x, y }
    if (!start) return
    this.dirty = false
    const end = this.move(start.x, start.y, dx, dy)
    return { ...end, dx: end.x - start.x, dy: end.y - start.y }
  }
}
