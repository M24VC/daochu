// A signed road distance (metres) interpolates cleanly across texels even when viewed from ground level.
// Rasterize only the union of the buffered polylines, never the models or their colours.
export function roadMask(ways: any[], lod: number) {
  const size = lod === 0 ? 1024 : lod === 1 ? 512 : 256,
    scale = size / 500,
    mask = new Uint8Array(size * size)
  // Place the concrete apron at the blind end of a driveway. Do not modify the
  // centreline, and never shorten asphalt on a junction or a through segment.
  const incidence = new Map<number, number>()
  const key = (x: number, y: number) => x * 100000 + y
  for (const [kind, , raised, , p] of ways) {
    if (raised || kind === 'rail') continue
    for (let i = 0; i < p.length; i += 2) {
      const k = key(p[i], p[i + 1])
      incidence.set(k, (incidence.get(k) || 0) + 1)
    }
  }
  for (const [kind, width, raised, , coords, , , total, embedded] of ways) {
    if (raised || embedded || kind === 'rail' || kind === 'track' || width < 2.5) continue
    const cap = (n: number) =>
      width <= 5.6 &&
      total > 6 &&
      ['residential', 'service', 'living_street', 'unclassified'].includes(kind) &&
      incidence.get(key(coords[n], coords[n + 1])) === 1
        ? -1.28
        : 0.24
    const startCap = cap(0),
      endCap = cap(coords.length - 2)
    const r = width * 0.5 * scale,
      margin = r + 2
    for (let i = 2; i < coords.length; i += 2) {
      const ax = coords[i - 2] * scale * 0.01 - 0.5,
        ay = coords[i - 1] * scale * 0.01 - 0.5
      const u = coords[i] * scale * 0.01 - 0.5 - ax,
        v = coords[i + 1] * scale * 0.01 - 0.5 - ay,
        L = Math.hypot(u, v)
      if (L < 0.001) continue
      const count = Math.ceil(L / 18),
        div = 1 / (L * L)
      for (let j = 0; j < count; j++) {
        const a = j / count,
          b = (j + 1) / count,
          x0 = Math.max(0, Math.floor(ax + Math.min(u * a, u * b) - margin)),
          x1 = Math.min(size - 1, Math.ceil(ax + Math.max(u * a, u * b) + margin))
        const y0 = Math.max(0, Math.floor(ay + Math.min(v * a, v * b) - margin)),
          y1 = Math.min(size - 1, Math.ceil(ay + Math.max(v * a, v * b) + margin))
        for (let y = y0; y <= y1; y++)
          for (let x = x0; x <= x1; x++) {
            const k = y * size + x
            if (mask[k] === 255) continue
            const px = x - ax,
              py = y - ay,
              t = Math.max(0, Math.min(1, (px * u + py * v) * div)),
              offset = r - Math.sqrt((px - u * t) ** 2 + (py - v * t) ** 2)
            // Butt caps at actual ends, round joins between consecutive segments.
            let d = offset
            if (i === 2) d = Math.min(d, (px * u + py * v) / L + Math.max(-L * 0.38, startCap * scale))
            if (i === coords.length - 2)
              d = Math.min(d, L - (px * u + py * v) / L + Math.max(-L * 0.38, endCap * scale))
            mask[k] = Math.max(mask[k], Math.min(255, Math.round(128 + d * 78)))
          }
      }
    }
  }
  return mask
}
