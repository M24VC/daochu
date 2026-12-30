import { arm, covered, type Passage } from './passage'
import { flight, offset } from './steps'
import { roadMask } from './roadMask'
import earcut from 'earcut'
import { unpack, hash, height, colors } from './world'
type V = [number, number, number]

const paint = (n: number) => [n >> 16, (n >> 8) & 255, n & 255].map((x) => Math.pow(x / 255, 2.2))
class Batch {
  p: number[] = []
  c: number[] = []
  u: number[] = []
  s: number[] = []
  idx: number[] = []
  ids: number[] = []
  owner = -1
  cladding = 10
  finishes: number[] = []
  vert(a: V, col: number[], u = 0, v = 0, s = 0) {
    this.p.push(a[0], a[2], -a[1])
    this.c.push(...col)
    this.u.push(u, v)
    this.s.push(s)
    this.ids.push(this.owner)
    this.finishes.push(this.cladding)
  }
  face(a: V, b: V, c: V, d: V, col: number, s = 0, u = 1, v = 1) {
    const i = this.p.length / 3,
      t = paint(col)
    // Integral offsets keep the atlas cell intact but give each bay its own furnishing seed.
    const shift = s > 0 ? Math.floor(hash(Math.round(a[0] * 10), Math.round(a[1] * 10)) * 211) : 0
    this.vert(a, t, shift, 0, s)
    this.vert(b, t, u + shift, 0, s)
    this.vert(c, t, u + shift, v, s)
    this.vert(d, t, shift, v, s)
    this.idx.push(i, i + 1, i + 2, i, i + 2, i + 3)
  }
  box(x: number, n: number, h: number, w: number, d: number, H: number, c: number, dx = 1, dy = 0) {
    const pt = (a: number, b: number, k = 0): V => [
      x + (a * w * dx - b * d * dy) / 2,
      n + (a * w * dy + b * d * dx) / 2,
      h + k,
    ]
    const ps = [pt(-1, -1), pt(1, -1), pt(1, 1), pt(-1, 1)],
      qs = [pt(-1, -1, H), pt(1, -1, H), pt(1, 1, H), pt(-1, 1, H)]
    for (let j = 0; j < 4; j++) {
      const k = (j + 1) % 4
      this.face(ps[j], ps[k], qs[k], qs[j], c)
    }
    this.face(qs[0], qs[1], qs[2], qs[3], c)
  }
  pack() {
    const p = new Float32Array(this.p),
      indices = new Uint32Array(this.idx)
    const normals = new Float32Array(p.length)
    for (let i = 0; i < indices.length; i += 3) {
      const a = 3 * indices[i],
        b = 3 * indices[i + 1],
        c = 3 * indices[i + 2]
      const x = p[b] - p[a],
        y = p[b + 1] - p[a + 1],
        z = p[b + 2] - p[a + 2]
      const u = p[c] - p[a],
        v = p[c + 1] - p[a + 1],
        w = p[c + 2] - p[a + 2]
      for (let j = i; j < i + 3; j++) {
        const k = 3 * indices[j]
        normals[k] += y * w - z * v
        normals[k + 1] += z * u - x * w
        normals[k + 2] += x * v - y * u
      }
    }
    for (let i = 0; i < p.length; i += 3) {
      const len = Math.hypot(normals[i], normals[i + 1], normals[i + 2]) || 1
      normals[i] /= len
      normals[i + 1] /= len
      normals[i + 2] /= len
    }
    return {
      p,
      normals,
      c: new Float32Array(this.c),
      uv: new Float32Array(this.u),
      s: new Float32Array(this.s),
      idx: indices,
      ids: new Int32Array(this.ids),
      cladding: new Uint8Array(this.finishes),
    }
  }
}
const wall = [
  0xf7f8f5, 0xbbc5c9, 0xb8decf, 0xffefd2, 0xdddedc, 0x95b9b7, 0xebe6d9, 0xc89a84, 0xc2cbd0, 0xfaf7f3,
  0xe1c7a9, 0xe7e9ed,
]
function fits(rings: number[][], x: number, y: number, dx: number, dy: number, w: number, d: number) {
  for (const side of [-1, 1])
    for (const end of [-1, 1]) {
      const px = (x + side * dx * w - end * dy * d) * 100,
        py = (y + side * dy * w + end * dx * d) * 100
      let inside = false
      for (const ring of rings)
        for (let i = 0, j = ring.length - 2; i < ring.length; j = i, i += 2)
          if (
            ring[i + 1] > py !== ring[j + 1] > py &&
            px < ((ring[j] - ring[i]) * (py - ring[i + 1])) / (ring[j + 1] - ring[i + 1]) + ring[i]
          )
            inside = !inside
      if (!inside) return false
    }
  return true
}
// Only the result of getImageData leaves the worker. Keep one scratch surface
// per configured resolution and reset pixels, transforms and clipping together.
// Drawing a tile is synchronous, so no other job can observe a half-painted lot.
const scratch = new Map<number, OffscreenCanvasRenderingContext2D>()
function raster(size: number, alpha = false) {
  const key = alpha ? -size : size
  let ctx = scratch.get(key)
  if (!ctx) {
    const canvas = new OffscreenCanvas(size, size)
    ctx = canvas.getContext('2d', { alpha, willReadFrequently: true })!
    scratch.set(key, ctx)
  } else if (ctx.reset) ctx.reset()
  else ctx.canvas.width = size
  return ctx
}

// The 251 × 251 samples are shared across tile boundaries. Interpolate the
// field contour in each mixed cell. Draw the bund only along that contour,
// never along a tile edge or the diagonals used to triangulate a mixed cell.
function paintLots(ctx: OffscreenCanvasRenderingContext2D, samples: Uint8Array) {
  const codes = [
    '',
    '#cececa',
    '#a3a49b',
    '#726880',
    '#97794a',
    '#92869e',
    '#544f60',
    '#eca730',
    '#719647',
    '#cb5440',
    '#544f60',
  ]
  const crop = new Path2D(),
    bund = new Path2D()
  // Reconstruct the continuous apron mask from samples shared between tiles.
  // Its alpha defines material weights, never a blur of the road or a screenshot.
  const low = raster(251, true),
    surface = low.canvas
  let lots = false
  const partial = (x: number, y: number, a: number, b: number, c: number, d: number) => {
    const corners = [
      [x, y, a],
      [x + 2, y, b],
      [x + 2, y + 2, c],
      [x, y + 2, d],
    ]
    for (const tri of [
      [0, 1, 2],
      [0, 2, 3],
    ]) {
      const out: number[][] = [],
        cut: number[][] = []
      for (let i = 0; i < 3; i++) {
        const p = corners[tri[i]],
          q = corners[tri[(i + 1) % 3]]
        if (p[2] >= 8) out.push(p)
        if (p[2] >= 8 !== q[2] >= 8) {
          const f = (7.5 - p[2]) / (q[2] - p[2]),
            v = [p[0] + (q[0] - p[0]) * f, p[1] + (q[1] - p[1]) * f]
          cut.push(v)
          out.push(v)
        }
      }
      if (!out.length) continue
      crop.moveTo(out[0][0], out[0][1])
      for (const v of out.slice(1)) crop.lineTo(v[0], v[1])
      crop.closePath()
      if (cut.length === 2) {
        bund.moveTo(cut[0][0], cut[0][1])
        bund.lineTo(cut[1][0], cut[1][1])
      }
    }
  }
  let fields = false
  for (let j = 0; j <= 250; j++) {
    const row = j * 251
    for (let i = 0; i <= 250; ) {
      const k = samples[row + i] & 15,
        start = i++
      while (i <= 250 && (samples[row + i] & 15) === k) i++
      if (!k) continue
      lots = true
      low.fillStyle = codes[k]
      low.fillRect(start, j, i - start, 1)
    }
    if (j === 250) continue
    let start = -1
    for (let i = 0; i < 250; i++) {
      const n = row + i,
        a = samples[n] >> 4,
        b = samples[n + 1] >> 4,
        c = samples[n + 252] >> 4,
        d = samples[n + 251] >> 4
      if (Math.min(a, b, c, d) >= 8) {
        if (start < 0) start = i
        fields = true
        continue
      }
      if (start >= 0) {
        crop.rect(start * 2, j * 2, (i - start) * 2, 2)
        start = -1
      }
      if (Math.max(a, b, c, d) >= 8) {
        fields = true
        partial(i * 2, j * 2, a, b, c, d)
      }
    }
    if (start >= 0) crop.rect(start * 2, j * 2, (250 - start) * 2, 2)
  }
  if (lots) {
    ctx.drawImage(surface, -1, -1, 502, 502)
  }
  if (fields) {
    ctx.fillStyle = '#9eda22'
    ctx.fill(crop)
    ctx.lineCap = 'round'
    ctx.lineWidth = 1.15
    ctx.strokeStyle = '#725637'
    ctx.stroke(bund)
    ctx.lineWidth = 0.49
    ctx.strokeStyle = '#a98a52'
    ctx.stroke(bund)
  }
}
function tile(r: any, lod: number, q: number[], forest: number) {
  const x0 = r.i * 500,
    y0 = r.j * 500,
    z = new Float32Array(10201),
    dz = new Int16Array(r.z.slice().buffer)
  // Accumulate quantised integers first, so shared edges get bit-identical heights.
  for (let k = 0, value = 0; k < z.length; k++) {
    value = (k % 101 ? value : 0) + dz[k]
    z[k] = value / 20
  }
  const h = (x: number, y: number) => height(z, x, y),
    b = new Batch(),
    street = new Batch(),
    tracks = new Batch(),
    trees: number[] = [],
    lamps: number[] = [],
    meta: any[] = []
  const size = lod == 0 ? q[4] : lod == 1 ? Math.min(q[4], 1024) : 256
  const ctx = raster(size, !!r.passages?.length)
  ctx.scale(size / 500, size / 500)
  for (let j = 0; j <= 100; j++)
    for (let i = 0; i <= 100; i++) {
      const k = j * 101 + i,
        v = r.cover[k],
        x = i * 5,
        y = j * 5
      ctx.fillStyle = v === 40 || v === 42 ? '#8c894f' : colors[v === 80 ? 30 : v] || '#929451'
      ctx.fillRect(x - 2.5, y - 2.5, 5.37, 5.37)
    }
  // Stable across LOD switches. Mesh and card placement is resolved by Furniture.
  const records = new Uint16Array(r.plants.slice().buffer)
  for (let i = 0; i < records.length; i += 3) {
    const u = records[i] / 20,
      v = records[i + 1] / 20,
      packed = records[i + 2]
    if (hash(x0 * 20 + records[i], y0 * 20 + records[i + 1]) >= q[5]) continue
    trees.push(u, h(u, v), -v, packed & 255, packed >> 8)
  }
  if (r.yard) paintLots(ctx, r.yard)
  ctx.lineJoin = 'round'
  // Follow each property rather than the square cells along a yard boundary.
  for (const rec of r.b) {
    const [id, ty, H, f, seed, how, shared, rings] = rec
    ctx.beginPath()
    for (const ring of rings) {
      ctx.moveTo(ring[0] / 100, ring[1] / 100)
      for (let n = 2; n < ring.length; n += 2) ctx.lineTo(ring[n] / 100, ring[n + 1] / 100)
      ctx.closePath()
    }
    ctx.lineWidth = ty === 'factory' ? 12 : ty === 'farm' ? 5.6 : 7.6
    ctx.strokeStyle = ty === 'farm' ? '#9f8459' : '#a3a49b'
    ctx.stroke()
    ctx.fillStyle = '#a3a49b'
    ctx.fill('evenodd')
    ctx.lineWidth = ty === 'factory' ? 8 : ty === 'farm' ? 3.8 : 4.8
    ctx.strokeStyle =
      ty === 'factory' ? '#9b9d9c' : ty === 'farm' ? '#9b805e' : seed % 6 === 0 ? '#cb5440' : '#cececa'
    ctx.stroke()
  }
  const signs = new Map<string, Map<number, boolean>>(),
    roofTank = new Set<number>()
  for (const [, , , level, , , , owner, edge, slot] of r.streetKit || []) {
    if (owner < 0) continue
    if (edge < 0) {
      if (edge === -2) roofTank.add(owner)
      continue
    }
    const key = owner + '-' + edge
    if (!signs.has(key)) signs.set(key, new Map())
    signs.get(key)!.set(slot, level - r.b[owner][8] / 20 > 4)
  }
  for (const [id, ty, H, f, seed, how, shared, rings, base, options = {}] of r.b) {
    b.owner = meta.length
    b.cladding = ty === 'factory' ? 13 + (seed % 2) : ty === 'school' ? 8 : 8 + (seed % 5)
    meta.push([
      id,
      how,
      ty,
      H,
      f,
      options.fronts?.reduce((n: number, o: number[]) => n + o[1], 0) || 0,
      options.clear || 0,
    ])
    const data: number[] = [],
      holes: number[] = []
    const shed = ty === 'factory',
      tank = ty === 'tank',
      school = ty === 'school',
      civic = school || ty === 'station' || ty === 'public',
      temple = ty === 'temple'
    const colour = tank
      ? 0xd1d0c8
      : school
        ? 0xe5ba87
        : temple
          ? 0xbb462d
          : ty === 'farm'
            ? 0xe1dcd2
            : shed
              ? 0xa6b0af
              : wall[seed % wall.length]
    let low = base / 20,
      high = low
    for (const ring of rings) {
      if (data.length) holes.push(data.length / 2)
      for (let i = 0; i < ring.length; i += 2) {
        const x = ring[i] / 100,
          y = ring[i + 1] / 100
        data.push(x, y)
        low = Math.min(low, h(x, y))
        high = Math.max(high, h(x, y))
      }
    }
    // The producer computes the finished level on the full regional terrain,
    // including neighbouring tiles. Use the recessed footprint at grade.
    const floor = base / 20,
      ceiling = options.arcade ? floor + options.clear : options.clear ? Math.max(options.deck || 0, high + options.clear) : 0,
      roof = Math.max(floor + H, ceiling + 2.7)
    if (!options.piers) {
      const old = b.cladding
      b.cladding = 9
      for (const ring of options.ground || rings) {
        for (let i = 0; i < ring.length; i += 2) {
          const j = (i + 2) % ring.length,
            x = ring[i] / 100,
            y = ring[i + 1] / 100,
            X = ring[j] / 100,
            Y = ring[j + 1] / 100
          const across = Math.max(0, -x, x - 500, -y, y - 500, -X, X - 500, -Y, Y - 500)
          const foot = Math.min(low - 2.5 - across, floor - 1.5)
          b.face(
            [x, y, foot],
            [X, Y, foot],
            [X, Y, floor],
            [x, y, floor],
            0x9e9a90,
            -1,
            Math.hypot(X - x, Y - y),
            floor - foot,
          )
          if (lod === 0 && Math.min(h(x, y), h(X, Y)) < floor - 0.58) {
            const dx = X - x,
              dy = Y - y,
              len = Math.hypot(dx, dy)
            if (len > 0.15)
              b.box((x + X) / 2, (y + Y) / 2, floor - 0.16, len, 0.125, 0.16, 0xbab6ab, dx / len, dy / len)
          }
        }
      }
      b.cladding = old
    }
    const row = new Map<number, number>(options.fronts || [])
    if (options.arcade) row.set(options.arcade[0], options.arcade[1])
    const outer = rings[0]
    let signed = 0
    for (let i = 0; i < outer.length; i += 2) {
      const j = (i + 2) % outer.length
      signed += outer[i] * outer[j + 1] - outer[j] * outer[i + 1]
    }
    let entrance = -1, frontage = 0
    if (civic) for (let i = 0; i < outer.length; i += 2) {
      const j = (i + 2) % outer.length
      const length = Math.hypot(outer[i] - outer[j], outer[i+1] - outer[j+1])
      if (!shared.includes(i/2) && length > frontage) { entrance = i; frontage = length }
    }
    // An alternative at-grade wall never alters the upper outline, identity, or stored source height.
    if (options.ground)
      for (const ring of options.ground) {
        for (let a = 0; a < ring.length; a += 2) {
          const k = (a + 2) % ring.length,
            x = ring[a] / 100,
            y = ring[a + 1] / 100,
            X = ring[k] / 100,
            Y = ring[k + 1] / 100
          const length = Math.hypot(x - X, y - Y)
          if (length < 0.02) continue
          const count = lod === 2 ? 1 : Math.max(1, Math.round(length / (options.bay || 4.9))),
            span = length / count
          const ux = (X - x) / length,
            uy = (Y - y) / length
          const point = (q: number, z: number): V => [x + q * ux, y + q * uy, z]
          for (let bay = 0; bay < count; bay++) {
            const left = bay * span,
              right = (bay + 1) * span,
              k = hash(seed + a, bay + 7)
            const style = civic ? 0 :
              (shared.length && !options.arcade) || tank || length < 2.1
                ? 0
                : shed
                  ? 3
                  : k < 0.21
                    ? 12
                    : k < 0.42
                      ? 13
                      : k < 0.58
                        ? 14
                        : 3
            const tint =
              ty === 'town' && count > 1 ? [colour, 0xc6beb1, 0x9aafa8, 0xe0caac][Math.floor(k * 4)] : colour
            b.face(
              point(left, floor),
              point(right, floor),
              point(right, ceiling),
              point(left, ceiling),
              civic ? 0x52676a : tint,
              style,
              lod === 2 ? Math.max(1, Math.round(length / 4.9)) : 1,
            )
            if (lod === 0 && span > 2.3 && (!shared.length || options.arcade) && ty === 'town') {
              const [x1, y1] = point((left + right) / 2, 0)
              const trim = [0x66746c, 0x8c4b39, 0x374c5a, 0xab8b56][Math.floor(k * 4)]
              b.box(x1, y1, ceiling - 0.55, span - 0.14, 0.2, 0.39, trim, ux, uy)
              if (k > 0.57) b.box(x1, y1, ceiling - 0.53, span - 0.38, 0.23, 0.32, 0xd3cdb9, ux, uy)
            }
          }
        }
      }
    if (options.arcade && lod < 2) {
      const [edge, bays, posts] = options.arcade
      const j = edge * 2,
        k = (j + 2) % outer.length
      const x = outer[j] / 100,
        y = outer[j + 1] / 100
      const u = outer[k] / 100 - x,
        v = outer[k + 1] / 100 - y,
        L = Math.hypot(u, v)
      const dx = u / L,
        dy = v / L,
        side = Math.sign(signed)
      const at = (d: number, inset: number) =>
        [x + dx * d - side * dy * inset, y + dy * d + side * dx * inset] as const
      const tint = [0xb8ab95, 0x849b93, 0xc3a587, 0x8294a1][seed % 4]
      b.box(...at(L / 2, 0.33), ceiling - 0.34, L, 0.54, 0.37, tint, dx, dy)
      for (let n = 0; n < bays; n++) {
        const m = (L * (n + 0.5)) / bays,
          width = L / bays
        b.box(...at(m, 1.34), ceiling - 0.15, 0.16, 2.5, 0.16, 0xb8b4ac, dx, dy)
        if (signs.get(b.owner + '-' + edge)?.has(n)) {
          b.box(...at(m, 0.06), ceiling - 0.5, width - 0.26, 0.12, 0.62, tint, dx, dy)
          continue
        }
        if (lod === 0 && hash(seed, n) > 0.35)
          b.box(
            ...at(m, 0.04),
            ceiling - 0.52,
            width - 0.34,
            0.16,
            0.42,
            [0x346458, 0xa44d30, 0x526676, 0xe7d7af][(seed + n) % 4],
            dx,
            dy,
          )
      }
      // Pavement follows the same terrain triangles as the walk surface.
      ctx.beginPath()
      ctx.moveTo(...at(0, 1.35))
      ctx.lineTo(...at(L, 1.35))
      ctx.lineWidth = 2.64
      ctx.strokeStyle = '#cececa'
      ctx.stroke()
      for (const column of options.ground.slice(-posts)) {
        const cx = (column[0] + column[4]) / 200,
          cy = (column[1] + column[5]) / 200
        const z = h(cx, cy)
        b.box(cx, cy, z - 0.25, 0.41, 0.41, 0.85, tint, dx, dy)
        b.box(cx, cy, ceiling - 0.52, 0.49, 0.49, 0.24, 0xd6cec0, dx, dy)
      }
      if (lod === 0)
        for (let n = 0; n < bays; n++) {
          const m = (L * (n + 0.5)) / bays
          b.box(...at(m, 1.52), ceiling - 0.09, 0.19, 1.22, 0.08, 0xeee6d5, dx, dy)
        }
    }
    if (options.piers)
      for (const [x, y] of options.piers) {
        const start = h(x, y) - 0.45
        b.box(x, y, start, 0.76, 0.76, ceiling - start, 0xb4afa1)
      }
    for (const ring of rings) {
      for (let i = 0; i < ring.length; i += 2) {
        const j = (i + 2) % ring.length,
          x = ring[i] / 100,
          y = ring[i + 1] / 100,
          X = ring[j] / 100,
          Y = ring[j + 1] / 100
        const len = Math.hypot(X - x, Y - y)
        if (len < 0.02) continue
        const units = Math.max(1, Math.round(len / 3.5)),
          dx = (X - x) / len,
          dy = (Y - y) / len
        const plain = shared.includes(i / 2) || len < 1.6 || tank
        const at = (d: number, k: number): V => [x + dx * d, y + dy * d, k]
        const m = plain ? 0 : shed ? 5 : school ? 4 : temple ? 6 : seed % 4 === 1 ? 7 : 1 + (seed % 2)
        // Break long fronts into structural bays. Keep an identical exterior outline at all LODs.
        const wallBand = (bottom: number, top: number, style: number, levels: number) => {
          if (plain || units < 3 || school || temple || lod === 2) {
            b.face(at(0, bottom), at(len, bottom), at(len, top), at(0, top), colour, style, units, levels)
            return
          }
          const run = 2 + ((seed >>> 3) % 3),
            step = len / units
          for (let j = 0; j < units; j++) {
            const v = hash(seed + i, j + 13),
              start = step * j,
              end = step * (j + 1),
              divider = (j + 1) % run === 0 && j < units - 1
            let pattern = style
            if (shed) pattern = divider ? 0 : v < 0.26 ? 3 : style
            else if (style === 3) pattern = v < 0.32 ? 1 : 3
            else if (divider || v < 0.23) pattern = 7
            else if (v > 0.64 && ty === 'town') pattern = style === 2 ? 1 : 2
            if (ty === 'town' && style !== 3 && v > 0.39)
              pattern = [8, 9, 10, 11][Math.floor(hash(seed + 37, j + i) * 4)]
            const color = divider && !plain ? 0xb4ada1 : colour
            b.face(
              at(start, bottom),
              at(end, bottom),
              at(end, top),
              at(start, top),
              color,
              pattern,
              1,
              levels,
            )
            if (lod === 0 && shed && j % 4 === 1) {
              const [sx, sy] = at((start + end) / 2, bottom + (top - bottom) * 0.49)
              b.box(sx, sy, bottom + (top - bottom) * 0.48, step * 1.12, 1.18, 0.15, 0x688587, dx, dy)
            }
            if (lod === 0 && divider) {
              const [a, bn] = at(end, bottom)
              b.box(a, bn, bottom, 0.18, 0.31, top - bottom, 0xbab3a7, dx, dy)
            }
            if (lod === 0 && !shed && style !== 3 && v > 0.6) {
              const [a, bn] = at(start + step / 2, bottom)
              for (let k = 0; k < levels; k++)
                b.box(
                  a,
                  bn,
                  bottom + ((k + 0.82) * (top - bottom)) / levels,
                  step * 0.88,
                  0.74,
                  0.13,
                  [0x687d79, 0x7a7c76, 0xa16957][seed % 3],
                  dx,
                  dy,
                )
            }
          }
        }
        const from = ceiling || floor
        if (civic) {
          const levels = Math.max(1, f - Number(!!ceiling)), pitch = (roof - from) / levels
          const band = (z: number, top: number, tint: number) =>
            b.face(at(0, z), at(len, z), at(len, top), at(0, top), tint)
          const station = ty === 'station'
          if (station) {
            const depth = roof-from, raised = !!options.piers
            const base = from + depth*(raised ? .23 : .16)
            band(from,base,0xaaa190)
            const levels = raised ? 1 : Math.max(1,f)
            for (let n=0; n<levels; n++) {
              const step = (roof-base)/levels, z = base+n*step, top = z+step*.44
              band(z,top,plain ? 0xc8c1b5 : 0x48585a)
              band(top,z+step,0xd2cbbf)
              if (lod<2 && len>1) b.box(...at(len/2,top),len,1.14,.14,0x847e72,dx,dy)
            }
            if (lod<2) {
              for (let j=0; j<units; j++) b.box(...at((j+.5)*len/units,from),.32,.46,depth,0xc8baa6,dx,dy)
              b.box(...at(len/2,roof-.24),len,raised ? 2.6 : 1.4,.35,0x686e6d,dx,dy)
              if (!raised && ring===outer && i===entrance) {
                b.box(...at(len/2,floor),len*.44,.49,2.93,0x304342,dx,dy)
                b.box(...at(len/2,floor+2.97),len*.94,6.4,.36,0xb9b3a6,dx,dy)
              }
            }
            continue
          }
          const trim = school ? 0xc79b7c : 0xb9b9af
          const entry = ring === outer && i === entrance && len > 4 && !options.piers
          if (plain || lod === 2) band(from, roof, trim)
          else {
            for (let n = 0; n < levels; n++) {
              const z = from + n * pitch, sill = z + (n || ceiling ? .34 : .09) * pitch
              const head = z + .81 * pitch
              band(z, sill, 0xe0ddd2)
              band(sill, head, (n + seed) % 3 ? 0x536567 : 0x677879)
              band(head, z + pitch, trim)
              if (!lod && len>1.6) {
                b.box(...at(len/2,head), len, .32, .115, 0xd2cec1, dx, dy)
                b.box(...at(len/2,sill+(head-sill)*.69), len, .12, .056, 0xbac0be, dx, dy)
              }
            }
            const bays = Math.max(1, Math.round(len / 4.2))
            for (let j = 0; j < bays; j++) {
              b.box(...at(len * j / bays, from), .37, .39, roof - from, 0xe2ded1, dx, dy)
              if (!lod) for (const f of [.33,.67])
                b.box(...at(len * (j+f) / bays, from), .066, .09, roof - from, 0xc6ccc9, dx, dy)
            }
          }
          if (entry && lod < 2) {
            const w = Math.min(len * .86, 9)
            b.box(...at(len/2, floor), w * .56, .32, 2.67, 0x324c50, dx, dy)
            b.box(...at(len/2, floor + 2.76), w, 3.6, .28, trim, dx, dy)
            for (const k of [-1,0,1]) b.box(...at(len/2+k*w*.28, floor), .14, .38, 2.76, 0xe7dfcf, dx, dy)
          }
          continue
        }
        if (!ceiling && lod < 2 && len > 3 && temple) {
          for (let i = 0; i <= units; i++)
            b.box(...at((len * i) / units, low - 0.45), 0.39, 1.1, H + 0.45, 0xa32920, dx, dy)
          for (let layer = 0; layer < 2; layer++) {
            const elevation = roof + layer * 1.7
            for (let q = 0; q < 10; q++) {
              const d = (q + 0.5) / 10
              const v = at(len * d, elevation + Math.pow(Math.abs(d - 0.5) * 2, 3) * 0.95)
              b.box(...v, len / 10 + 0.04, layer ? 1.5 : 2.65, 0.33, 0xbf4d1e, dx, dy)
              b.box(v[0], v[1], v[2] + 0.34, len / 10 + 0.03, layer ? 1.5 : 2.65, 0.12, 0xe59d39, dx, dy)
            }
          }
        }
        if (!ceiling && lod < 2 && len > 4 && shed) {
          b.box(...at(len * 0.48, floor + H * 0.59), len * 0.66, 2, 0.18, 0x688999, dx, dy)
          for (let a = 2; a < len; a += 5) b.box(...at(a, floor), 0.16, 0.34, H, 0x87928f, dx, dy)
        }
        const shops = ring === outer && !options.arcade ? signs.get(b.owner + '-' + i / 2) : undefined
        const bays =
          ring === outer
            ? (row.get(i / 2) ?? (shops ? Math.max(1, Math.round(len / 5)) : undefined))
            : undefined
        if (bays && !plain) {
          const step = len / bays,
            dir = signed > 0 ? 1 : -1,
            first = ceiling || floor
          const storeys = Math.max(1, f - (ceiling ? 1 : 0)),
            baseLevel = (roof - first) / storeys
          const palette = [0xfff4e0, 0xdbd9ce, 0xffffff, 0xb8dcce, 0xa1bcbd, 0xbecad2, 0xf1f3f1, 0xd3b296]
          for (let n = 0; n < bays; n++) {
            const sign = shops?.has(n),
              blade = shops?.get(n)
            const u = n * step,
              v = u + step,
              mid = (u + v) / 2,
              vary = hash(seed + i * 11, n + 1),
              wallTone = palette[(seed + Math.floor(vary * 4)) % palette.length]
            b.cladding = 8 + Math.floor(vary * 5)
            const awning = [0x687d74, 0x805c4c, 0x917b64, 0x526c76][Math.floor(vary * 4)]
            const atOffset = (d: number, z: number, out: number): V => [
              x + dx * d + dy * dir * out,
              y + dy * d - dx * dir * out,
              z,
            ]
            const top = roof + (0.18 + 0.48 * hash(n + 2, seed + i)),
              balcony = vary > 0.46
            const floorEnd = storeys === 1 ? roof : first + baseLevel
            const lintel = sign && !blade ? Math.min(floor + 2.54, floorEnd - 0.58) : floorEnd
            const sill = sign && !blade ? Math.max(floor + 3.56, floorEnd) : floorEnd
            if (lintel < sill) b.face(at(u, lintel), at(v, lintel), at(v, sill), at(u, sill), wallTone)
            if (sign) {
              // Shallow wall anchors bridge the 4 mm setback to the fixing plate.
              const hanger = blade ? u + 0.34 : mid
              for (const side of [-1, 1])
                b.box(
                  ...atOffset(
                    hanger + (blade ? 0 : side * 0.46),
                    blade ? floor + 4.4 + side * 0.4 : floor + Math.min(3.1, baseLevel - 0.16),
                    0.005,
                  ),
                  0.09,
                  0.01,
                  0.07,
                  0x5c6466,
                  dx,
                  dy,
                )
            }
            if (blade)
              b.face(at(u, from), at(u + 0.56, from), at(u + 0.56, roof), at(u, roof), wallTone)
            b.face(
              at(u + (blade ? 0.56 : 0), from),
              at(v, from),
              at(v, lintel),
              at(u + (blade ? 0.56 : 0), lintel),
              wallTone,
              sign
                ? 3
                : ceiling
                  ? [4, 8, 9, 11][Math.floor(vary * 4)]
                  : vary < 0.53
                    ? 3
                    : vary < 0.73
                      ? 12
                      : 13,
              1,
            )
            if (storeys > 1)
              b.face(
                at(u + (blade ? 0.56 : 0), sill),
                at(v, sill),
                at(v, roof),
                at(u + (blade ? 0.56 : 0), roof),
                wallTone,
                [1, 2, 7, 8, 9, 10, 11][Math.floor(hash(seed + 42 + i, n + 12) * 7)],
                vary < 0.4 ? 1 : 2,
                storeys - 1,
              )
            b.box(...at(mid, roof), step, 0.21, top - roof, wallTone, dx, dy)
            // A small setback storey creates a stepped roofline with no new parcel, footprint or ID.
            if (
              !roofTank.has(b.owner) &&
              vary > 0.73 &&
              f >= 2 &&
              f <= 5 &&
              how !== 'photo_lv' &&
              how !== 'osm_lv'
            ) {
              const depth = Math.min(3.6, step * 0.74),
                cx = atOffset(mid, roof, -depth / 2 - 0.26)
              if (fits(rings, cx[0], cx[1], dx, dy, step * 0.46, depth / 2)) {
                b.box(...cx, step * 0.92, depth, 2.85, wallTone, dx, dy)
                const a = atOffset(u + 0.23, roof + 0.38, -0.23),
                  d = atOffset(v - 0.23, roof + 0.38, -0.23)
                b.face(a, d, [d[0], d[1], roof + 2.81], [a[0], a[1], roof + 2.81], wallTone, 1)
              }
            }
            if (!roofTank.has(b.owner) && lod === 0 && f >= 2 && vary > 0.32 && vary < 0.61) {
              const [tx, tn] = atOffset(mid, roof, -1.4)
              if (fits(rings, tx, tn, dx, dy, 0.65, 0.65)) {
                const edge = (k: number, v: number): V => [
                  tx + Math.cos((k * Math.PI) / 5) * 0.62,
                  tn + Math.sin((k * Math.PI) / 5) * 0.62,
                  roof + v,
                ]
                for (let i = 0; i < 10; i++) {
                  b.face(edge(i, 0.05), edge(i + 1, 0.05), edge(i + 1, 1.52), edge(i, 1.52), 0xbec6c7)
                  b.face(
                    edge(i, 1.52),
                    edge(i + 1, 1.52),
                    [tx, tn, roof + 1.73],
                    [tx, tn, roof + 1.73],
                    0xbfc6c7,
                  )
                }
              }
            }
            if (lod === 0) {
              b.box(...atOffset(u + 0.08, from, 0), 0.16, 0.26, roof - from, 0xaaa292, dx, dy)
              if (sign) {
                // A narrow drip cap above the lintel. Keep the blade support strip clear.
                if (!blade)
                  b.box(...atOffset(mid, floor + 3.55, 0.2), step - 0.28, 0.42, 0.06, awning, dx, dy)
                continue
              }
              b.box(...atOffset(mid, floorEnd - 0.22, 0.26), step - 0.08, 0.72, 0.16, awning, dx, dy)
              if (!ceiling && vary > 0.38) {
                b.box(...atOffset(mid, floorEnd - 0.98, 0.23), step - 0.28, 0.31, 0.66, 0x5c6261, dx, dy)
                b.box(
                  ...atOffset(mid, floorEnd - 0.92, 0.4),
                  step - 0.41,
                  0.05,
                  0.54,
                  [0xe8dfbf, 0x9c423b, 0x3d6574, 0xb98d59][n % 4],
                  dx,
                  dy,
                )
              }
              if (!ceiling && f > 1 && balcony)
                for (let j = 1; j < Math.min(5, f); j++) {
                  const level = floor + j * baseLevel
                  b.box(...atOffset(mid, level, 0.34), step - 0.13, 0.94, 0.15, 0xc8bdad, dx, dy)
                  b.box(...atOffset(mid, level + 0.11, 0.77), step - 0.13, 0.1, 0.53, wallTone, dx, dy)
                  b.box(...atOffset(mid, level + 0.92, 0.77), step - 0.13, 0.075, 0.075, 0x494f51, dx, dy)
                  for (let bar = 0; bar < 8; bar++)
                    b.box(
                      ...atOffset(u + 0.16 + ((step - 0.32) * bar) / 7, level + 0.6, 0.77),
                      0.033,
                      0.035,
                      0.33,
                      0x505659,
                      dx,
                      dy,
                    )
                }
              if (storeys > 1 && vary > 0.3) {
                b.box(...atOffset(v - 0.6, floorEnd + 0.66, 0.19), 0.82, 0.52, 0.54, 0xd1d0c3, dx, dy)
                b.box(...atOffset(v - 0.6, floorEnd + 0.72, 0.46), 0.46, 0.04, 0.4, 0x636965, dx, dy)
              }
            }
          }
          b.cladding = 8 + (seed % 5)
          continue
        }
        if (ceiling) {
          wallBand(
            from,
            roof,
            plain ? 0 : ty === 'station' ? 4 : m,
            Math.max(1, Math.round((roof - from) / 3.25)),
          )
          continue
        }
        if (lod === 0 && len > 2.5 && !plain && !tank) {
          const za = h(x, y),
            zb = h(X, Y)
          b.face(
            [x + dy * 0.02, y - dx * 0.02, za - 0.28],
            [X + dy * 0.02, Y - dx * 0.02, zb - 0.28],
            [X + dy * 0.02, Y - dx * 0.02, zb + 0.21],
            [x + dy * 0.02, y - dx * 0.02, za + 0.21],
            0x746c62,
          )
        }
        if (!plain && f > 1 && !shed) {
          const mid = floor + H / f
          wallBand(from, mid, school ? 4 : seed % 5 < 2 ? 1 : 3, 1)
          wallBand(mid, roof, m, f - 1)
          if (lod === 0 && len > 3) {
            const a = at(len / 2, mid - 0.18)
            b.box(
              ...a,
              len,
              seed % 3 === 0 ? 1.45 : 0.52,
              0.2,
              [0xbab7a2, 0x7f9990, 0x8f6c62][seed % 3],
              dx,
              dy,
            )
            const pa = at(len / 2, roof)
            b.box(...pa, len, 0.2, 0.48, colour, dx, dy)
            if (seed % 4 === 0)
              for (let j = 0; j <= units; j++) {
                const c = at((j * len) / units, from)
                b.box(...c, 0.32, 1.15, mid - from, colour, dx, dy)
              }
          }
          if (lod === 0 && len > 4 && seed % 3 !== 2 && len < 60)
            for (let l = 1; l < Math.min(f, 6); l++) {
              const [cx, cy, cz] = at(len * 0.5, floor + (H * l) / f)
              b.box(cx, cy, cz, len, 1.65, 0.16, 0xb3ab9f, dx, dy)
              for (const side of [-1, 1]) {
                const rail = (z: number, d: number, c: number) =>
                  b.box(cx - dy * 0.8 * side, cy + dx * 0.8 * side, cz + z, len, 0.075, d, c, dx, dy)
                rail(0.18, 0.39, 0xa49d91)
                rail(0.88, 0.075, 0x575a52)
              }
              if (l % 2 === 1 && len > 3.5) {
                const [u, v] = at(len * 0.27, cz)
                b.box(u, v, cz + 0.52, 0.89, 1.15, 0.66, 0xe6e2ce, dx, dy)
                b.box(u, v, cz + 0.62, 0.49, 1.18, 0.44, 0x6c7572, dx, dy)
              }
            }
        } else wallBand(from, roof, m, shed ? 1 : Math.max(1, f))
      }
    }
    if (lod < 2) {
      ctx.fillStyle = '#302d2420'
      ctx.strokeStyle = '#33291e33'
      ctx.lineWidth = 1.7
      ctx.setLineDash([])
      ctx.beginPath()
      for (const ring of rings) {
        ctx.moveTo(ring[0] / 100, ring[1] / 100)
        for (let k = 2; k < ring.length; k += 2) ctx.lineTo(ring[k] / 100, ring[k + 1] / 100)
        ctx.closePath()
      }
      ctx.fill('evenodd')
      ctx.stroke()
    }
    // Sheds, houses in fields and public institutions keep distinct eaves even on concave lots.
    if (lod < 2 && (shed || temple || school || ty === 'farm')) {
      for (let j = 0; j < outer.length; j += 2) {
        const k = (j + 2) % outer.length,
          x = outer[j] / 100,
          y = outer[j + 1] / 100,
          dx = outer[k] / 100 - x,
          dy = outer[k + 1] / 100 - y,
          len = Math.hypot(dx, dy)
        if (len < 1.5) continue
        b.box(
          x + dx / 2,
          y + dy / 2,
          roof - 0.21,
          len + 0.19,
          shed ? 1.21 : school ? 0.82 : 1.12,
          0.24,
          temple ? 0x9e3924 : school ? 0xf3dec4 : shed ? 0x466976 : 0xa65337,
          dx / len,
          dy / len,
        )
      }
    }
    const ids = earcut(data, holes),
      off = b.p.length / 3,
      rc = paint(
        shed
          ? [0x608092, 0xa4a5a6, 0x9a5648][seed % 3]
          : temple
            ? 0xbf4c2b
            : ty === 'farm'
              ? 0xb56742
              : school
                ? 0xc3b198
                : tank
                  ? 0xcacac4
                  : [
                      0x979c9e, 0xb4afa1, 0x718885, 0xa1493a, 0x648697, 0x958d87, 0x963f37, 0x999997,
                      0x7e817f, 0x808e93,
                    ][(seed >>> 7) % 10],
      )
    b.cladding = 15
    for (let i = 0; i < data.length; i += 2) b.vert([data[i], data[i + 1], roof], rc)
    b.cladding = ty === 'factory' ? 13 + (seed % 2) : 8 + (seed % 5)
    for (const v of ids) b.idx.push(v + off)
    if (ceiling) {
      const start = b.p.length / 3
      for (let i = 0; i < data.length; i += 2) b.vert([data[i], data[i + 1], ceiling], paint(0x999586))
      for (let i = 0; i < ids.length; i += 3)
        b.idx.push(start + ids[i], start + ids[i + 2], start + ids[i + 1])
    }
    // Use the same footprint at all ranges. Ridge and eave dimensions follow its longest edge.
    if ((shed || temple || ty === 'farm') && !holes.length && data.length >= 6) {
      let longest = 0,
        dx = 1,
        dy = 0,
        cx = 0,
        cy = 0
      for (let i = 0; i < data.length; i += 2) {
        const j = (i + 2) % data.length,
          a = data[j] - data[i],
          b = data[j + 1] - data[i + 1],
          l = Math.hypot(a, b)
        cx += data[i]
        cy += data[i + 1]
        if (l > longest) {
          longest = l
          dx = a / l
          dy = b / l
        }
      }
      cx /= data.length / 2
      cy /= data.length / 2
      let width = Infinity,
        span = 0,
        convex = true,
        turn = 0
      for (let i = 0; i < data.length; i += 2) {
        const j = (i + 2) % data.length,
          k = (i + 4) % data.length
        const cross =
          (data[j] - data[i]) * (data[k + 1] - data[j + 1]) -
          (data[j + 1] - data[i + 1]) * (data[k] - data[j])
        if (Math.abs(cross) > 0.01) {
          if (turn * cross < 0) convex = false
          turn = cross
        }
        const dist = (data[i + 1] - cy) * dx - (data[i] - cx) * dy
        width = Math.min(width, dist)
        span = Math.max(span, dist)
      }
      if (convex && longest > 2) {
        const top = Math.min(temple ? 3.2 : 1.65, (span - width) * 0.15),
          color = temple
            ? 0xb54422
            : ty === 'farm'
              ? [0x66879a, 0xa65736, 0x8c8c8c][seed % 3]
              : [0x608092, 0xa4a5a6, 0x9a5648][seed % 3]
        const cap: V = [cx, cy, roof + top + 0.05]
        for (let i = 0; i < data.length; i += 2) {
          const j = (i + 2) % data.length
          const corner = (k: number): V => [data[k], data[k + 1], roof + 0.03]
          const ridge = (idx: number): V => {
            const u = (data[idx] - cx) * dx + (data[idx + 1] - cy) * dy,
              dist = u * (temple ? 0.42 : 0.78)
            return [cx + dx * dist, cy + dy * dist, roof + top + 0.05]
          }
          b.face(corner(i), corner(j), ridge(j), ridge(i), color)
          if (temple && lod < 2) {
            const a = corner(i),
              c = corner(j)
            b.face(a, c, [c[0], c[1], roof + 0.45], [a[0], a[1], roof + 0.45], 0xd8862d)
          }
        }
      }
    }
    if (
      lod < 2 &&
      !tank &&
      !shed &&
      ty !== 'farm' &&
      !temple &&
      ids.length &&
      !civic && seed % 3 === 1 &&
      !roofTank.has(b.owner)
    ) {
      let max = 0,
        cx = 0,
        cy = 0
      for (let i = 0; i < ids.length; i += 3) {
        const [a, d, e] = ids.slice(i, i + 3).map((v) => v * 2),
          area = Math.abs(
            (data[a] - data[e]) * (data[d + 1] - data[e + 1]) -
              (data[d] - data[e]) * (data[a + 1] - data[e + 1]),
          )
        if (area > max) {
          max = area
          cx = (data[a] + data[d] + data[e]) / 3
          cy = (data[a + 1] + data[d + 1] + data[e + 1]) / 3
        }
      }
      if (max > 18) b.box(cx, cy, roof, 2.7, 2.3, 1.65, shed ? 0x64828a : 0xbfb8a7)
      if (max > 18 && lod === 0)
        for (let t = 0; t < 10; t++) {
          const pt = (k: number, z: number): V => [
            cx + Math.cos((k * Math.PI) / 5) * 0.61,
            cy + Math.sin((k * Math.PI) / 5) * 0.61,
            roof + 1.65 + z,
          ]
          b.face(pt(t, 0), pt(t + 1, 0), pt(t + 1, 1.38), pt(t, 1.38), 0xc0c6c3)
          b.face(pt(t, 1.38), pt(t + 1, 1.38), [cx, cy, roof + 3.17], [cx, cy, roof + 3.17], 0xa8b0ac)
        }
    }
  }
  for (const poly of r.wet) {
    ctx.beginPath()
    for (const ring of poly) {
      ctx.moveTo(ring[0] / 100, ring[1] / 100)
      for (let j = 2; j < ring.length; j += 2) ctx.lineTo(ring[j] / 100, ring[j + 1] / 100)
      ctx.closePath()
    }
    ctx.lineWidth = 1.65
    ctx.strokeStyle = '#8e926a'
    ctx.stroke()
    ctx.fillStyle = '#427c70'
    ctx.fill('evenodd')
  }
  const barriers = ['hedge', 'fence', 'wall', 'retaining_wall', 'guard_rail', 'city_wall']
  if (lod < 2)
    for (const [x, y, a, level, run, rise, length] of r.approaches) {
      const dx = Math.cos(a),
        dy = Math.sin(a)
      const point = (u: number, v: number, z: number): V => [x + dx * u - dy * v, y + dy * u + dx * v, z]
      ctx.beginPath()
      ctx.moveTo(x, y)
      ctx.lineTo(x + dx * length, y + dy * length)
      ctx.lineWidth = 1.53
      ctx.strokeStyle = '#cececa'
      ctx.stroke()
      const { count, landing, pitch, step } = flight(run, rise)
      // A projected entrance is only shown where the clear approach actually
      // reaches an outer wall. Its orientation follows that edge exactly.
      const frame = (u: number, v: number, top: number, d: number, width: number, H: number, col: number) =>
        street.box(x + dx * u - dy * v, y + dy * u + dx * v, level + top, d, width, H, col, dx, dy)
      frame(0.075, 0, 0, 0.14, 1.51, 2.37, 0x867965)
      frame(0.16, 0, 0.025, 0.04, 1.29, 2.2, 0x3a4849)
      frame(0.19, 0, 0.18, 0.03, 0.045, 2.04, 0xb8b6a9)
      frame(0.19, 0, 1.78, 0.03, 1.3, 0.045, 0xb8b6a9)
      frame(0.21, 0.105, 0.82, 0.035, 0.055, 0.32, 0xe4d6af)
      // First drop is the vertical front of the landing. No horizontal face under it.
      const slab = Math.max(0.2, step + 0.02)
      frame(landing / 2, 0, -slab, landing, 1.53, slab, 0xb4ada0)
      if (rise > 0.8) {
        for (const side of [-0.69, 0.69]) {
          const bars = Math.ceil(run / 1.5)
          for (let j = 0; j <= bars; j++) {
            const d = landing + ((run - landing) * j) / bars
            const foot = -offset(run, rise, d) - 0.04
            frame(d, side, foot, 0.044, 0.044, 0.89 - (rise * j) / bars - foot, 0x555e5f)
          }
          street.face(
            point(landing, side, level + 0.83),
            point(run, side, level - rise + 0.83),
            point(run, side, level - rise + 0.9),
            point(landing, side, level + 0.9),
            0x7e8480,
          )
        }
      }
      for (let k = count > 1 ? 1 : 0; k < count; k++) {
        const l = landing + pitch * (count > 1 ? k - 1 : 0),
          r = l + pitch,
          top = level - step * k,
          back = count === 1 ? level - rise : top
        const left = point(l, -0.7, top),
          right = point(l, 0.7, top),
          u = point(r, -0.7, back),
          v = point(r, 0.7, back)
        street.face(left, u, v, right, k % 2 ? 0xb6b3aa : 0xc8c6bb)
        const bottom =
          Math.min(h(left[0], left[1]), h(right[0], right[1]), h(u[0], u[1]), h(v[0], v[1]), back) - 0.25
        if (count > 1)
          street.face(u, v, point(r, 0.7, top - rise / count), point(r, -0.7, top - rise / count), 0x84817c)
        for (const sign of [-0.7, 0.7])
          street.face(
            point(l, sign, bottom),
            point(r, sign, bottom),
            point(r, sign, back),
            point(l, sign, top),
            0x99968f,
          )
      }
    }
  // Test road furniture against neighbouring carriageways, including across tile borders.
  const corridors = new Map<number, number[][]>()
  if (lod === 0)
    for (const [kind, width, raised, , line, id] of r.ways) {
      if (raised || kind === 'rail' || barriers.includes(kind) || width < 2.4) continue
      for (let i = 2; i < line.length; i += 2) {
        const x = line[i - 2] / 100,
          y = line[i - 1] / 100,
          X = line[i] / 100,
          Y = line[i + 1] / 100,
          radius = width / 2 + 0.55
        const seg = [x, y, X - x, Y - y, radius * radius, id]
        for (
          let row = Math.floor((Math.min(y, Y) - radius) / 20);
          row <= Math.floor((Math.max(y, Y) + radius) / 20);
          row++
        )
          for (
            let col = Math.floor((Math.min(x, X) - radius) / 20);
            col <= Math.floor((Math.max(x, X) + radius) / 20);
            col++
          ) {
            const key = row * 100 + col
            if (!corridors.has(key)) corridors.set(key, [])
            corridors.get(key)!.push(seg)
          }
      }
    }
  function crosses(pt: V, id: number, tx: number, ty: number) {
    const [x, y] = pt,
      segments = corridors.get(Math.floor(y / 20) * 100 + Math.floor(x / 20))
    if (!segments) return false
    for (const [a, b, u, v, r, other] of segments) {
      // Looped OSM ways can cross their own approach. Only exempt parallel segments.
      if (other === id && Math.abs(u * ty - v * tx) < 0.28 * Math.hypot(u, v)) continue
      const k = Math.min(1, Math.max(0, ((x - a) * u + (y - b) * v) / (u * u + v * v || 1)))
      if ((x - a - u * k) ** 2 + (y - b - v * k) ** 2 < r) return true
    }
    return false
  }
  ctx.lineJoin = 'round'
  ctx.lineCap = 'round'
  // Lay continuous shoulders first so intersections cannot paint over a road surface.
  for (const [ty, w, bridge, , line, seed] of r.ways) {
    if (bridge || ty === 'rail' || barriers.includes(ty) || ty === 'track' || w < 2.5) continue
    const a = Math.floor(line.length / 4) * 2,
      u = Math.min(100, Math.max(0, Math.round(line[a] / 500))),
      v = Math.min(100, Math.max(0, Math.round(line[a + 1] / 500)))
    const town = r.cover[u + v * 101] === 50
    ctx.beginPath()
    for (let i = 0; i < line.length; i += 2) ctx.lineTo(line[i] / 100, line[i + 1] / 100)
    ctx.setLineDash([])
    ctx.lineWidth = w + (town ? (w > 6 ? 5.3 : 2.8) : 1.32)
    ctx.strokeStyle = town ? (w > 5 && seed % 3 !== 1 ? '#d05547' : '#cececa') : '#9f8459'
    ctx.stroke()
  }

  for (const pass of [0, 1, 2])
    for (const [ty, w, bridge, lanes, p, seed, start, total, embedded] of r.ways) {
      // The elevated concourse is already the floor of this contained pedestrian link.
      if (embedded) continue
      const rail = ty === 'rail',
        fence = barriers.includes(ty),
        oneWay = !!r.oneWay?.[seed],
        trunk = ['motorway','trunk','primary','secondary','tertiary'].includes(ty),
        main = (trunk || ['residential','unclassified'].includes(ty)) && w >= (oneWay ? 3.2 : 5.2),
        count = Math.max(oneWay ? 1 : 2, lanes || Math.floor(w / 3.1)),
        double = !oneWay && (w >= 7 || count > 2 || trunk),
        asphalt = w >= 2.5 && ty !== 'track'
      const furniture = rail ? tracks : street
      if (rail) tracks.owner = seed | 0
      if (!bridge && !fence) {
        if (pass === 2 && (!main || rail || lod === 0 || oneWay)) continue
        ctx.beginPath()
        for (let a = 0; a < p.length; a += 2) ctx.lineTo(p[a] / 100, p[a + 1] / 100)
        ctx.lineWidth = pass === 0 ? w + (asphalt ? 0.52 : 0.36) : pass === 1 ? w : 0.19
        ctx.strokeStyle =
          pass === 0 ? '#a4a69d' : pass === 2 ? '#ffe6a3' : rail ? '#81776d' : asphalt ? '#a4a69d' : '#aa9f89'
        ctx.setLineDash(pass === 2 && !double ? [4, 4] : [])
        ctx.lineDashOffset = -start
        ctx.stroke()
      }
      if (pass !== 1 || (!bridge && !rail && !fence && ((!main && (!asphalt || w < 3.6)) || lod !== 0)))
        continue
      let dist = start
      for (let a = 2; a < p.length; a += 2) {
        const u = p[a - 2] / 100,
          v = p[a - 1] / 100,
          X = p[a] / 100,
          Y = p[a + 1] / 100,
          len = Math.hypot(X - u, Y - v)
        if (!len) continue
        const dx = (X - u) / len,
          dy = (Y - v) / len
        const point = (s: number, o: number, k: number): V => {
          const x = u + dx * s - dy * o,
            y = v + dy * s + dx * o
          return [
            x,
            y,
            h(x, y) +
              k +
              (bridge ? Math.min(5, Math.max(0, Math.min(dist + s, total - dist - s) * 0.12)) + 0.14 : 0),
          ]
        }
        for (let t = 0; t < len; t += 4) {
          const end = Math.min(len, t + 4),
            [x, y] = point((end + t) / 2, 0, 0)
          if (x < 0 || x >= 500 || y < 0 || y >= 500) continue
          if (
            lod === 0 &&
            !bridge &&
            !rail &&
            !fence &&
            asphalt &&
            w >= 3.6 &&
            (main || r.cover[Math.round(y / 5) * 101 + Math.round(x / 5)] === 50)
          ) {
            const s = dist + t
            if (s > Math.min(w, 4) && s + end - t < total - Math.min(w, 4))
              for (const side of [-1, 1]) {
                const o = side * (w * 0.5 + 0.08),
                  c = Math.floor(s / 3) % 2 === 0 ? 0xaaa89f : 0x99968c
                if ([t, (t + end) * 0.5, end].some((a) => crosses(point(a, o, 0), seed, dx, dy))) continue
                street.face(
                  point(t, o, -0.14),
                  point(end, o, -0.14),
                  point(end, o, 0.095),
                  point(t, o, 0.095),
                  c,
                )
                street.face(
                  point(t, o, 0.095),
                  point(end, o, 0.095),
                  point(end, o + 0.19 * side, 0.095),
                  point(t, o + 0.19 * side, 0.095),
                  0xbcbab2,
                )
                // Worn edge and a sloped gutter catch the light at walking height.
                const outer = o + side * 0.25,
                  inner = o + side * 0.54
                street.face(
                  point(t, outer, 0.082),
                  point(end, outer, 0.082),
                  point(end, inner, 0.018),
                  point(t, inner, 0.018),
                  0xaaa79b,
                )
                if (Math.floor(s / 4) % 4 === 1 && end - t > 1.2) {
                  for (let n = 0; n < 7; n++) {
                    const at = t + 0.13 + n * 0.095
                    street.face(
                      point(at, o - side * 0.05, 0.105),
                      point(at + 0.046, o - side * 0.05, 0.105),
                      point(at + 0.046, outer, 0.105),
                      point(at, outer, 0.105),
                      0x484941,
                    )
                  }
                }
              }
          }
          if (
            !rail &&
            !fence &&
            lod === 0 &&
            main &&
            (bridge || !crosses(point((t + end) / 2, 0, 0), seed, dx, dy))
          ) {
            const stripe = (s: number, e: number, o: number, width: number, color: number) =>
              street.face(
                point(s, o - width, 0.044),
                point(e, o - width, 0.044),
                point(e, o + width, 0.044),
                point(s, o + width, 0.044),
                color,
              )
            for (const side of [-1, 1]) {
              const offset = side * (w * 0.5 - 0.36)
              if (bridge || !crosses(point((t + end) / 2, offset, 0), seed, dx, dy))
                stripe(t, end, offset, 0.072, 0xe1dfca)
            }
            const dash = (o: number, color: number) => {
              for (let a = Math.floor((dist + t) / 8) * 8 - dist; a < end; a += 8)
                if (a + 4 > t) stripe(Math.max(a, t), Math.min(a + 4, end), o, .07, color)
            }
            // On odd two-way sections assign the extra lane to one direction.
            const split = Math.floor(count/2)
            for (let lane = 1; lane < count; lane++) {
              const o = w * (lane/count - .5)
              if (oneWay || lane !== split) dash(o, 0xf1f1e8)
              else if (double) for (const d of [-.145, .145]) stripe(t, end, o+d, .075, 0xffc32b)
              else dash(o, 0xffc32b)
            }
          }
          if (fence)
            street.face(
              point(t, 0, -0.3),
              point(end, 0, -0.3),
              point(end, 0, 1.7),
              point(t, 0, 1.7),
              ty==='hedge' ? 0x516c40 : 0x9d9c91,
            )
          if (bridge) {
            furniture.face(
              point(t, -w / 2, 0),
              point(end, -w / 2, 0),
              point(end, w / 2, 0),
              point(t, w / 2, 0),
              0x696a68,
            )
            for (const o of [-w / 2, w / 2])
              furniture.face(
                point(t, o, -0.4),
                point(end, o, -0.4),
                point(end, o, 0.6),
                point(t, o, 0.6),
                0xb9b6ab,
              )
          }
          if (rail) {
            if (!bridge)
              furniture.face(
                point(t, -1.52, 0.065),
                point(end, -1.52, 0.065),
                point(end, 1.52, 0.065),
                point(t, 1.52, 0.065),
                0x887e70,
              )
            for (const o of [-0.6, 0.6])
              furniture.face(
                point(t, o - 0.09, 0.18),
                point(end, o - 0.09, 0.18),
                point(end, o + 0.09, 0.18),
                point(t, o + 0.09, 0.18),
                0x4b433f,
              )
            if (!lod)
              for (let i = t; i < end; i += 0.8)
                furniture.face(
                  point(i, -1, 0.09),
                  point(i, 1, 0.09),
                  point(i + 0.18, 1, 0.09),
                  point(i + 0.18, -1, 0.09),
                  0x564b41,
                )
          }
        }
        dist += len
      }
    }
  if (lod < 2) {
    const mark = (x: number, y: number, a: number, L: number, depth: number, col: number, lift = 0.045) => {
      const dx = Math.cos(a),
        dy = Math.sin(a)
      const v = (u: number, v: number): V => {
        const X = x + dx * u - dy * v,
          N = y + dy * u + dx * v
        return [X, N, h(X, N) + lift]
      }
      street.face(v(-L / 2, -depth / 2), v(L / 2, -depth / 2), v(L / 2, depth / 2), v(-L / 2, depth / 2), col)
    }
    if (r.yard && lod === 0) {
      const bays: number[][] = []
      const free = (x: number, y: number) => {
        if (x < 1 || y < 1 || x > 499 || y > 499) return false
        const v = r.yard[Math.round(y / 2) * 251 + Math.round(x / 2)]
        return v === 10
      }
      for (const [ty, w, bridge, , line, id, start, total] of r.ways) {
        if (bridge || w < 2.6 || w > 10 || ty === 'rail' || ty === 'track' || total < 14) continue
        let dist = start
        for (let i = 2; i < line.length; i += 2) {
          const x = line[i - 2] / 100,
            y = line[i - 1] / 100,
            ux = line[i] / 100 - x,
            uy = line[i + 1] / 100 - y,
            L = Math.hypot(ux, uy)
          const dx = ux / L,
            dy = uy / L,
            angle = Math.atan2(dy, dx)
          for (const side of [-1, 1]) {
            const o = (w / 2 + 5.9) * side
            for (let d = Math.ceil((dist + 1.5) / 2.55) * 2.55 - dist; d < L - 1.45; d += 2.55) {
              const a = x + d * dx - o * dy,
                b = y + d * dy + o * dx
              if (!free(a, b) || crosses([a, b, 0], id, dx, dy)) continue
              let clear = true
              for (const u of [-1.25, 0, 1.25])
                for (const v of [-2.3, 0, 2.3]) {
                  const X = a + dx * u - dy * v,
                    Y = b + dy * u + dx * v
                  if (!free(X, Y) || Math.abs(h(X, Y) - h(a, b)) > 0.39 || crosses([X, Y, 0], id, dx, dy))
                    clear = false
                }
              if (
                !clear ||
                bays.some(
                  ([x0, y0, way, segment, bank]) =>
                    (way !== id || segment !== i || bank !== side) && (a - x0) ** 2 + (b - y0) ** 2 < 31,
                )
              )
                continue
              bays.push([a, b, id, i, side])
              // Join short strips on the same height function as the asphalt.
              for (const k of [-1.215, 1.215])
                for (let j = 0; j < 6; j++) {
                  const v = (j - 2.5) * 0.78
                  mark(a + dx * k - dy * v, b + dy * k + dx * v, angle, 0.105, 0.78, 0xd5d1b7, 0.038)
                }
              mark(a - dy * side * 2.3, b + dx * side * 2.3, angle, 2.53, 0.105, 0xdad4b8, 0.039)
            }
          }
          dist += L
        }
      }
    }
    for (const [x, y, a, w] of r.joins || []) {
      const dx = Math.cos(a),
        dy = Math.sin(a)
      const count = Math.floor((w - 0.6) / 0.77)
      for (let k = 0; k < count; k++) {
        const t = (k - (count - 1) * 0.5) * 0.77
        mark(x - dy * t, y + dx * t, a, 2.52, 0.385, 0xeee9d7, 0.065)
      }
      mark(x + dx * 1.95 - dy * w * 0.245, y + dy * 1.95 + dx * w * 0.245, a, 0.33, w * 0.44, 0xece9df, 0.07)
    }
    // The open water stays outside the tunnel. Recess the dark portal beneath its concrete lintel.
    for (const [x, y, a, radius] of r.mouths || []) {
      const dx = Math.cos(a),
        dy = Math.sin(a),
        z = h(x, y),
        H = Math.min(1.35, 0.36 + radius * 0.42)
      if (radius === 0) {
        mark(x, y, a, 0.61, 0.86, 0x232e2e, 0.052)
        for (let k = -2; k <= 2; k++)
          mark(x + dx * k * 0.14, y + dy * k * 0.14, a, 0.045, 0.85, 0x969787, 0.074)
        continue
      }
      const piece = (
        u: number,
        v: number,
        base: number,
        length: number,
        width: number,
        height: number,
        col: number,
      ) => street.box(x + u * dx - v * dy, y + u * dy + v * dx, z + base, length, width, height, col, dx, dy)
      for (const side of [-1, 1]) piece(-0.44, side * (radius + 0.11), -0.25, 2.1, 0.23, H + 0.25, 0x979489)
      piece(0.49, 0, -0.24, 1.08, radius * 2, H + 0.24, 0x202b2a)
      piece(0.32, 0, H, 1.48, 2 * radius + 0.58, 0.2, 0xb2afa3)
      piece(0.81, 0, H + 0.2, 0.28, 2 * radius + 0.48, 0.22, 0x878578)
    }
    for (const [id, x, y, a, seed, ex, ey, ez] of r.decor || []) {
      const dx = Math.cos(a),
        dy = Math.sin(a),
        z = h(x, y)
      if (id === 1 && ex != null) {
        const heading = Math.atan2(ey, ex),
          u = Math.cos(heading),
          v = Math.sin(heading)
        for (const offset of [-0.61, 0.04, 0.61]) {
          const line = (f: number, top: number): V => [
            x + f * ex - v * offset,
            y + f * ey + u * offset,
            z + 8.38 + ez * f + top - 1.15 * 4 * f * (1 - f),
          ]
          for (let i = 0; i < 10; i++)
            street.face(
              line(i * 0.1, 0),
              line((i + 1) * 0.1, 0),
              line((i + 1) * 0.1, 0.035),
              line(i * 0.1, 0.035),
              0x302e2a,
            )
        }
      }
      if (id === 0) lamps.push(x + dx * 2.22, z + 7.8, -y - dy * 2.22)
      // Only the mapped parking mask above authorises a painted bay.
      if (id >= 12) {
        street.box(x, y, z - 0.08, 0.62, 0.65, 0.55, seed % 2 ? 0x91513b : 0x86786b, dx, dy)
        street.box(x, y, z + 0.41, 0.71, 0.74, 0.1, 0xb38568, dx, dy)
      }
      if (id === 6 || id === 7) {
        mark(x, y, a, 1.1, 1.1, 0x60503b, 0.058)
        for (const k of [-1, 1]) {
          street.box(x + dx * 0.58 * k, y + dy * 0.58 * k, z - 0.12, 0.11, 1.24, 0.27, 0x8a8277, dx, dy)
          street.box(x - dy * 0.58 * k, y + dx * 0.58 * k, z - 0.12, 1.1, 0.11, 0.27, 0x8a8277, dx, dy)
        }
      }
    }
  }
  if (lod < 2)
    for (const [x, y, k] of r.points) {
      let best = Infinity,
        dx = 1,
        dy = 0,
        w = 4
      for (const [ty, width, bridge, , line] of r.ways) {
        if (width < 3 || ty === 'rail') continue
        for (let j = 2; j < line.length; j += 2) {
          const a = line[j - 2] / 100,
            b = line[j - 1] / 100,
            u = line[j] / 100 - a,
            v = line[j + 1] / 100 - b,
            L = Math.hypot(u, v)
          if (L < 0.05) continue
          const t = Math.min(1, Math.max(0, ((x - a) * u + (y - b) * v) / (L * L))),
            d = Math.hypot(x - a - u * t, y - b - v * t) - Math.min(width, 14) * 0.03
          if (d < best) {
            best = d
            dx = u / L
            dy = v / L
            w = width
          }
        }
      }
      const [sx,sy] = arm(r.passages,x0+x,y0+y,dx,dy,w/2+.56),
        reach = Math.hypot(sx,sy), px = x+sx, py = y+sy,
        base = h(px, py),
        top = base + 5.6
      street.box(px, py, base - 0.45, 0.18, 0.18, 6.3, 0x73746b)
      if (k === 'traffic_signals') {
        street.box((x + px) / 2, (y + py) / 2, top, 0.13, reach + 0.15, 0.15, 0x62655e, -sy/reach, sx/reach)
        street.box(x, y, top - 0.57, 0.36, 1.45, 0.59, 0x272e2b, dx, dy)
        street.box(x + dy * 0.43, y - dx * 0.43, top - 0.455, 0.39, 0.3, 0.3, 0xeb5832, dx, dy)
      }
      if (k !== 'pole') {
        street.box(px, py, top + 0.21, 0.85, 0.32, 0.13, 0xe1ddc6, dx, dy)
        lamps.push(px, top + 0.23, -py)
      }
    }
  // Apply exact parking polygons after noisy lots and shoulders, below
  // the asphalt distance mask. Keep interior holes, even across tile seams.
  const polygon = (rings:number[][], fill:string) => {
    ctx.beginPath()
    for (const p of rings) {
      ctx.moveTo(p[0]/100,p[1]/100)
      for (let j=2;j<p.length;j+=2) ctx.lineTo(p[j]/100,p[j+1]/100)
      ctx.closePath()
    }
    ctx.fillStyle=fill
    ctx.fill('evenodd')
  }
  for (const rings of r.paving || []) polygon(rings,'#a3a49b')
  for (const p of r.islands || []) {
    polygon([p],'#799055')
    const edge = (i:number, offset:number, up:number):V => {
      const n=p.length, a=(i+n-2)%n, b=(i+2)%n, dx=p[b]-p[a], dy=p[b+1]-p[a+1]
      const k=offset/(Math.hypot(dx,dy)||1), x=p[i]/100+dy*k, y=p[i+1]/100-dx*k
      return [x,y,h(x,y)+up]
    }
    for (let i=0;i<p.length;i+=2) {
      const j=(i+2)%p.length, [x,y]=edge(i,0,0)
      if (x<0 || x>=500 || y<0 || y>=500) continue
      street.face(edge(i,0,-.12),edge(j,0,-.12),edge(j,0,.16),edge(i,0,.16),0x918f83)
      street.face(edge(i,0,.16),edge(j,0,.16),edge(j,-.31,.16),edge(i,-.31,.16),0xc8c3b6)
      street.face(edge(i,-.31,.16),edge(j,-.31,.16),edge(j,-.31,-.03),edge(i,-.31,-.03),0x9e9c93)
      street.face(edge(i,.23,.047),edge(j,.23,.047),edge(j,.38,.047),edge(i,.38,.047),0xf8f6e7)
    }
  }
  // Punch only the open cuts through the terrain alpha channel. The earth
  // over the roof remains intact for the upper road, buildings and rails.
  tracks.owner = -1
  ctx.globalCompositeOperation = 'destination-out'
  ctx.fillStyle = '#000'
  for (const row of (r.passages || []) as Passage[]) {
    const [,kind,width,flow,,curve] = row, half = width/2
    const beyond = (j:number) => {
      const p = curve[j]
      for (const [, , , , , c] of r.passages as Passage[]) if (c !== curve) {
        for (const k of [0,c.length-1]) if (c[k][0]===p[0] && c[k][1]===p[1] && c[k][2]===p[2])
          return c[k ? k-1 : 1]
      }
      return p
    }
    const prev = beyond(0), next = beyond(curve.length-1)
    const at = (i:number, side:number, up=0):V => {
      const [x,y,,z] = curve[i], a = curve[i-1] || prev, b = curve[i+1] || next
      const dx = b[0]-a[0], dy = b[1]-a[1], k = side/(Math.hypot(dx,dy)||1)
      return [x-x0-dy*k,y-y0+dx*k,z+up]
    }
    for (let i=1; i<curve.length; i++) {
      const a = curve[i-1], b = curve[i], roof = covered(row,a,b)
      const x = (a[0]+b[0])/2-x0, y = (a[1]+b[1])/2-y0
      const strip = (s:number,t:number,z:number,h:number,c:number) =>
        tracks.face(at(i-1,s,z),at(i,s,h),at(i,t,h),at(i-1,t,z),c)
      if (!roof) {
        ctx.beginPath()
        for (const p of [at(i-1,-half),at(i,-half),at(i,half),at(i-1,half)]) ctx.lineTo(p[0],p[1])
        ctx.closePath(); ctx.fill()
      }
      if (x<0 || x>=500 || y<0 || y>=500) continue
      strip(-half-.11,half+.11,.01,.01,roof ? 0x434444 : 0x666867)
      if (roof) {
        strip(-half,half,a[2]-.38,b[2]-.38,0x939792)
        for (const j of [i-1,i]) {
          const n = j===i ? i+1 : i-2
          if (curve[n] && covered(row,curve[j],curve[n])) continue
          const z = curve[j][2]
          tracks.face(at(j,-half,z-.42),at(j,half,z-.42),at(j,half,z+.08),at(j,-half,z+.08),0xc2bdae)
        }
      }
      for (const sign of [-1,1]) {
        const side = sign*half, outer = side+sign*.26, lip = roof ? -.36 : .68
        const za = a[2]+lip, zb = b[2]+lip
        const skirt = Math.min(1.14,za,zb)
        tracks.face(at(i-1,side,-.08),at(i,side,-.08),at(i,side,skirt),at(i-1,side,skirt),0x616764)
        tracks.face(at(i-1,side,skirt),at(i,side,skirt),at(i,side,zb),at(i-1,side,za),i%4 ? 0xa4a399 : 0x9c9b93)
        if (!roof) {
          strip(side,outer,za,zb,0xc3c2b8)
          tracks.face(at(i-1,outer,-.05),at(i,outer,-.05),at(i,outer,zb),at(i-1,outer,za),0x838581)
        }
        if (width>2.5) strip(side-sign*.23, side-sign*.12,.026,.026,0xefefe4)
        if (!flow && width>=5.2 && (kind==='tertiary' || i%3)) {
          const d = kind==='tertiary' ? sign*.14 : sign*.035
          strip(d-.06,d+.06,.028,.028,0xffc32b)
        }
        if (!lod && i%4===1 && roof && sign===1)
          tracks.box(x,y,(a[3]+b[3]+a[2]+b[2])/2-.47,1.1,.18,.1,0xffedc1)
      }
    }
  }
  // Transfer render-ready ground data. Accumulate everything off the UI thread.
  const groundP = new Float32Array(z.length * 3),
    groundN = new Float32Array(z.length * 3)
  for (let k = 0; k < z.length; k++) {
    const i = k % 101,
      j = Math.floor(k / 101),
      dx = (z[k + (i < 100 ? 1 : 0)] - z[k - (i > 0 ? 1 : 0)]) / (i === 0 || i === 100 ? 5 : 10),
      dy = (z[k + (j < 100 ? 101 : 0)] - z[k - (j > 0 ? 101 : 0)]) / (j === 0 || j === 100 ? 5 : 10),
      factor = 1 / Math.hypot(dx, 1, dy)
    groundP[k * 3] = i * 5
    groundP[k * 3 + 1] = z[k]
    groundP[k * 3 + 2] = -j * 5
    groundN[k * 3] = -dx * factor
    groundN[k * 3 + 1] = factor
    groundN[k * 3 + 2] = dy * factor
  }
  const buildings = b.pack(),
    fixed = street.pack(),
    railway = tracks.pack(),
    verified = new Uint8Array(buildings.ids.length)
  const trustworthy = meta.map((a) => ['osm_h', 'ov_h', 'ov_lv', 'osm_lv'].includes(a[1]))
  for (let j = 0; j < verified.length; j++) verified[j] = +trustworthy[buildings.ids[j]]
  for (const batch of [buildings, fixed, railway]) {
    if (!batch.p.every(Number.isFinite)) throw Error('Non-finite geometry')
    if (batch !== buildings) {
      batch.uv = new Float32Array(0)
      batch.cladding = new Uint8Array(0)
      batch.s = new Float32Array(0)
      if (batch === fixed) batch.ids = new Int32Array(0)
    }
  }
  return {
    asphalt: roadMask(r.ways, lod),
    groundP,
    groundN,
    verified,
    x0,
    y0,
    z,
    // A transferable CPU raster does not make WebGL synchronise with another GPU
    // canvas context when the camera enters a new LOD. Keep full-resolution RGBA.
    texture: new Uint8Array(ctx.getImageData(0, 0, size, size).data.buffer),
    build: buildings,
    street: fixed,
    tracks: railway,
    trees: new Float32Array(trees),
    lamps,
    decor: r.decor || [],
    streetKit: r.streetKit || [],
    meta,
  }
}
self.onmessage = async ({ data: d }) => {
  try {
    const r = await unpack(d.url)
    const t = tile(r, d.lod, d.q, d.forest)
    const buf = [
      t.z.buffer,
      t.asphalt.buffer,
      t.groundP.buffer,
      t.groundN.buffer,
      t.verified.buffer,
      t.trees.buffer,
      t.texture.buffer,
      ...Object.values(t.build).map((x) => x.buffer),
      ...Object.values(t.street).map((x) => x.buffer),
      ...Object.values(t.tracks).map((x) => x.buffer),
    ]
    ;(self as any).postMessage({ ...d, ...t }, buf)
  } catch (e) {
    ;(self as any).postMessage({ error: String(e), key: d.key })
  }
}
