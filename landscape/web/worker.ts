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
  vert(a: V, col: number[], u = 0, v = 0, s = 0) {
    this.p.push(a[0], a[2], -a[1])
    this.c.push(...col)
    this.u.push(u, v)
    this.s.push(s)
    this.ids.push(this.owner)
  }
  face(a: V, b: V, c: V, d: V, col: number, s = 0, u = 1, v = 1) {
    const i = this.p.length / 3,
      t = paint(col)
    this.vert(a, t, 0, 0, s)
    this.vert(b, t, u, 0, s)
    this.vert(c, t, u, v, s)
    this.vert(d, t, 0, v, s)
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
    }
  }
}
const wall = [
  0xd5c7b0, 0xcfb393, 0xb6c2bb, 0xe8dfcb, 0xa49282, 0xbaac9d, 0xd6d0bc, 0xb89882, 0xbaa599, 0xd5c3b4,
]
function tile(r: any, lod: number, q: number[]) {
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
    trees: number[] = [],
    lamps: number[] = [],
    meta: any[] = []
  const size = lod == 0 ? q[4] : lod == 1 ? Math.min(q[4], 1024) : 256
  const canvas = new OffscreenCanvas(size, size),
    ctx = canvas.getContext('2d', { alpha: false })!
  ctx.scale(size / 500, size / 500)
  for (let j = 0; j <= 100; j++)
    for (let i = 0; i <= 100; i++) {
      const k = j * 101 + i,
        v = r.cover[k],
        x = i * 5,
        y = j * 5
      ctx.fillStyle = colors[v === 80 ? 30 : v] || '#929451'
      ctx.fillRect(x - 2.5, y - 2.5, 5.37, 5.37)
      if (v === 50) {
        const u = hash(x0 + x, y0 + y)
        ctx.fillStyle = `rgba(85,76,58,${0.05 + u * 0.045})`
        ctx.fillRect(x - 2.5, y - 2.5, 5.32, 5.32)
      }
      if (v === 40 || v === 42) {
        const a = x0 + x,
          b = y0 + y,
          R = Math.floor(b / 40),
          L = Math.floor((a + 13 * R) / 55),
          seed = hash(R, L),
          offset = (a + 13 * R) % 55
        ctx.fillStyle = ['#94a84e', '#b2b766', '#85a759', '#909d59', '#779451', '#b7ad68'][
          Math.floor(seed * 6)
        ]
        ctx.fillRect(x - 2.5, y - 2.5, 5.37, 5.37)
        ctx.fillStyle = '#36451d55'
        if (b % 40 === 0) ctx.fillRect(x - 2.6, y - 2.5, 5.2, 0.95)
        if (offset < 5) ctx.fillRect(x - 2.5, y - 2.5, 0.9, 5.2)
        if (lod < 2) {
          ctx.fillStyle = '#57663944'
          for (let k = 0; k < 5; k++) {
            if (seed < 0.55) ctx.fillRect(x - 2.5 + k, y - 2.5, 0.25, 5.2)
            else ctx.fillRect(x - 2.5, y - 2.5 + k, 5.2, 0.24)
          }
        }
      }
      if (
        (v === 10 || v === 42 || v === 30) &&
        i < 100 &&
        j < 100 &&
        !(r.block[k >> 3] & (128 >> k % 8))
      ) {
        const seed = hash(x0 + x, y0 + y),
          chance = v === 10 ? 0.53 : v === 42 ? 0.4 : 0.026
        if (seed > chance * q[5] * [1, 0.6, 0.14][lod]) continue
        const a = x + hash(x + x0 + 3, y + y0) * 3.6 - 1.8,
          c = y + hash(y + y0 + 5, x + x0) * 3.6 - 1.8
        trees.push(a, h(a, c) - 0.3, -c, 4 + hash(x + x0, y + y0 + 7) * 7, hash(y + y0, x + x0))
      }
    }
  for (const [id, ty, H, f, seed, how, shared, rings, base] of r.b) {
    b.owner = meta.length
    meta.push([id, how, ty, H])
    const data: number[] = [],
      holes: number[] = []
    const shed = ty === 'factory',
      tank = ty === 'tank',
      school = ty === 'school',
      temple = ty === 'temple'
    const colour = tank ? 0xd1d0c8 : school ? 0xe4c595 : temple ? 0xba6243 : wall[seed % wall.length]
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
    const floor = Math.min(base / 20 + 0.7, high),
      roof = floor + H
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
            b.face(
              at(0, bottom),
              at(len, bottom),
              at(len, top),
              at(0, top),
              colour,
              style,
              units,
              levels,
            )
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
            if (shed) pattern = divider ? 0 : style
            else if (style === 3) pattern = v < 0.32 ? 1 : 3
            else if (divider || v < 0.23) pattern = 7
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
            if (lod === 0 && divider) {
              const [a, bn] = at(end, bottom)
              b.box(a, bn, bottom, 0.18, 0.31, top - bottom, 0xbab3a7, dx, dy)
            }
            if (lod === 0 && !shed && style !== 3 && v > 0.7) {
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
        const from = low - 1.4
        if (lod === 0 && len > 2.5 && !plain && !tank) {
          const mid = at(len * 0.5, floor - 0.4)
          b.box(...mid, len, 0.18, 0.72, 0x7e7b72, dx, dy)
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
      ctx.fillStyle = '#302d2440'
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
    const ids = earcut(data, holes),
      off = b.p.length / 3,
      rc = paint(
        shed ? [0x618a96, 0x7e9b9a, 0x9a6659][seed % 3] : temple ? 0xbf4c2b : tank ? 0xcacac4 : 0x938e82,
      )
    for (let i = 0; i < data.length; i += 2) b.vert([data[i], data[i + 1], roof], rc)
    for (const v of ids) b.idx.push(v + off)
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
              ? [0x648793, 0xa65736, 0x687c77][seed % 3]
              : [0x618a96, 0x7e9b9a, 0x9a6659][seed % 3]
        const cap: V = [cx, cy, roof + top + 0.05]
        for (let i = 0; i < data.length; i += 2) {
          const j = (i + 2) % data.length
          const corner = (k: number): V => [data[k], data[k + 1], roof + 0.03]
          b.face(corner(i), corner(j), cap, cap, color)
          if (temple && lod < 2) {
            const a = corner(i),
              c = corner(j)
            b.face(a, c, [c[0], c[1], roof + 0.45], [a[0], a[1], roof + 0.45], 0xd8862d)
          }
        }
      }
    }
    if (lod < 2 && !tank && !shed && ty !== 'farm' && !temple && ids.length && seed % 3 === 1) {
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
    ctx.lineWidth = 2.3
    ctx.strokeStyle = '#8e926a'
    ctx.stroke()
    ctx.fillStyle = '#518180'
    ctx.fill('evenodd')
  }
  const barriers = ['fence', 'wall', 'retaining_wall', 'guard_rail', 'city_wall']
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
  for (const pass of [0, 1, 2])
    for (const [ty, w, bridge, lanes, p, seed, start, total] of r.ways) {
      const rail = ty === 'rail',
        fence = barriers.includes(ty),
        main = w >= 7,
        asphalt = w >= 2.5 && ty !== 'track'
      if (!bridge && !fence) {
        if (pass === 2 && (!main || rail || lod === 0)) continue
        ctx.beginPath()
        for (let a = 0; a < p.length; a += 2) ctx.lineTo(p[a] / 100, p[a + 1] / 100)
        ctx.lineWidth = pass === 0 ? w + (asphalt ? 1 : 0.36) : pass === 1 ? w : 0.19
        ctx.strokeStyle =
          pass === 0
            ? '#aaa89b'
            : pass === 2
              ? '#ffe6a3'
              : rail
                ? '#81776d'
                : asphalt
                  ? '#56585a'
                  : '#aa9f89'
        ctx.setLineDash(pass === 2 ? [5, 3] : [])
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
              (bridge
                ? Math.min(5, Math.max(0, Math.min(dist + s, total - dist - s) * 0.12)) + 0.14
                : 0),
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
                if ([t, (t + end) * 0.5, end].some((a) => crosses(point(a, o, 0), seed, dx, dy)))
                  continue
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
            for (let a = Math.floor((dist + t) / 8) * 8 - dist; a < end; a += 8)
              if (a + 4 > t) stripe(Math.max(a, t), Math.min(a + 4, end), 0, 0.092, 0xf2cd76)
          }
          if (fence)
            street.face(
              point(t, 0, -0.3),
              point(end, 0, -0.3),
              point(end, 0, 1.7),
              point(t, 0, 1.7),
              0x9d9c91,
            )
          if (bridge) {
            street.face(
              point(t, -w / 2, 0),
              point(end, -w / 2, 0),
              point(end, w / 2, 0),
              point(t, w / 2, 0),
              0x696a68,
            )
            for (const o of [-w / 2, w / 2])
              street.face(
                point(t, o, -0.4),
                point(end, o, -0.4),
                point(end, o, 0.6),
                point(t, o, 0.6),
                0xb9b6ab,
              )
          }
          if (rail && lod < 2) {
            for (const o of [-0.6, 0.6])
              street.face(
                point(t, o - 0.09, 0.18),
                point(end, o - 0.09, 0.18),
                point(end, o + 0.09, 0.18),
                point(t, o + 0.09, 0.18),
                0x4b433f,
              )
            if (!lod)
              for (let i = t; i < end; i += 0.8)
                street.face(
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
      const reach = w / 2 + 0.56,
        px = x + dy * reach,
        py = y - dx * reach,
        base = h(px, py),
        top = base + 5.6
      street.box(px, py, base - 0.45, 0.18, 0.18, 6.3, 0x73746b)
      if (k === 'traffic_signals') {
        street.box((x + px) / 2, (y + py) / 2, top, 0.13, reach + 0.15, 0.15, 0x62655e, dx, dy)
        street.box(x, y, top - 0.57, 0.36, 1.45, 0.59, 0x272e2b, dx, dy)
        street.box(x + dy * 0.43, y - dx * 0.43, top - 0.455, 0.39, 0.3, 0.3, 0xeb5832, dx, dy)
      }
      if (k !== 'pole') {
        street.box(px, py, top + 0.21, 0.85, 0.32, 0.13, 0xe1ddc6, dx, dy)
        lamps.push(px, top + 0.23, -py)
      }
    }
  return {
    x0,
    y0,
    z,
    texture: canvas.transferToImageBitmap(),
    build: b.pack(),
    street: street.pack(),
    trees: new Float32Array(trees),
    lamps,
    meta,
  }
}
self.onmessage = async ({ data: d }) => {
  try {
    const r = await unpack(d.url)
    const t = tile(r, d.lod, d.q)
    const buf = [
      t.z.buffer,
      t.trees.buffer,
      t.texture,
      ...Object.values(t.build).map((x) => x.buffer),
      ...Object.values(t.street).map((x) => x.buffer),
    ]
    ;(self as any).postMessage({ ...d, ...t }, buf)
  } catch (e) {
    ;(self as any).postMessage({ error: String(e), key: d.key })
  }
}
